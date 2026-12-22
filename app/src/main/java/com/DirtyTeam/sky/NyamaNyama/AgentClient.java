package com.DirtyTeam.sky.NyamaNyama;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;

final class AgentClient {

    private static final int CONNECT_MS = 2500;
    private static final int RECOMMEND_READ_MS = 30000;
    private static final int GET_READ_MS = 8000;
    private static final String[] HOSTS = hosts();
    private static volatile String chosenHost;

    private static String[] hosts() {
        java.util.LinkedHashSet<String> hosts = new java.util.LinkedHashSet<>();
        hosts.add("http://127.0.0.1:8765");
        if (BuildConfig.AGENT_HOST != null && !BuildConfig.AGENT_HOST.isEmpty()) {
            hosts.add(BuildConfig.AGENT_HOST);
        }
        hosts.add("http://10.0.2.2:8765");
        return hosts.toArray(new String[0]);
    }

    private AgentClient() {
    }

    static final class FeedAnswer {
        final List<Offer> offers;
        final boolean fromDatabase;
        final long validUntil;
        final List<String> warnings;

        FeedAnswer(List<Offer> offers, boolean fromDatabase, List<String> warnings, long validUntil) {
            this.offers = offers;
            this.fromDatabase = fromDatabase;
            this.validUntil = validUntil;
            this.warnings = warnings;
        }
    }

    static final class PlaceAnswer {
        final double[] point;
        final String warning;

        PlaceAnswer(double[] point, String warning) {
            this.point = point;
            this.warning = warning;
        }
    }

    static FeedAnswer recommend(String sessionJson) throws Exception {
        JSONObject body = new JSONObject(post("/recommend", sessionJson));
        return new FeedAnswer(
                offersFrom(body),
                body.optBoolean("fromDatabase"),
                warningsFrom(body), body.optLong("valid_until", 0)
        );
    }

    static FeedAnswer discover(double latitude, double longitude) throws Exception {
        String query = "/discover?latitude=" + latitude + "&longitude=" + longitude + "&limit=30";
        JSONObject body = new JSONObject(get(query, 15000));
        return new FeedAnswer(
                offersFrom(body),
                true,
                warningsFrom(body),
                0
        );
    }

    static List<Offer> menu() throws Exception {
        return readOffers(get("/menu"));
    }

    static List<Offer> menu(String restaurant) throws Exception {
        if (restaurant == null || restaurant.trim().isEmpty()) {
            return menu();
        }
        return readOffers(get("/menu?restaurant=" + URLEncoder.encode(restaurant, "UTF-8")));
    }

    static PlaceAnswer locate(String restaurant, double latitude, double longitude) throws Exception {
        String query = "/locate?restaurant=" + URLEncoder.encode(restaurant, "UTF-8")
                + "&latitude=" + latitude
                + "&longitude=" + longitude;
        JSONObject body = new JSONObject(get(query));
        double[] point = null;
        if (!body.isNull("lat") && !body.isNull("lon")) {
            point = new double[]{body.getDouble("lat"), body.getDouble("lon")};
        }
        String warning = body.isNull("warning") ? "" : body.optString("warning", "");
        if ("null".equals(warning) || point != null) {
            warning = "";
        }
        return new PlaceAnswer(point, warning.isEmpty() ? null : warning);
    }

    static List<String> sections(String restaurant, String dish) throws Exception {
        String query = "/sections?restaurant=" + URLEncoder.encode(restaurant, "UTF-8")
                + "&dish=" + URLEncoder.encode(dish, "UTF-8");
        JSONObject body = new JSONObject(get(query));
        JSONArray array = body.optJSONArray("sections");
        List<String> sections = new ArrayList<>();
        if (array == null) {
            return sections;
        }
        for (int i = 0; i < array.length(); i++) {
            String name = array.optString(i);
            if (!name.isEmpty()) {
                sections.add(name);
            }
        }
        return sections;
    }

    private static String post(String path, String json) throws Exception {
        byte[] bytes = json.getBytes(StandardCharsets.UTF_8);
        java.io.IOException last = null;
        String[] order;
        try {
            order = chosenHost == null ? reachable() : new String[]{chosenHost};
        } catch (java.io.IOException error) {
            throw error;
        }
        for (int attempt = 0; attempt < 2; attempt++) {
            for (String host : order) {
                HttpURLConnection connection = (HttpURLConnection) new URL(host + path).openConnection();
                connection.setConnectTimeout(CONNECT_MS);
                connection.setReadTimeout(RECOMMEND_READ_MS);
                connection.setRequestMethod("POST");
                connection.setDoOutput(true);
                connection.setRequestProperty("Content-Type", "application/json; charset=utf-8");
                try {
                    try (java.io.OutputStream output = connection.getOutputStream()) {
                        output.write(bytes);
                    }
                    chosenHost = host;
                    return read(connection);
                } catch (java.io.IOException error) {
                    last = error;
                    chosenHost = null;
                    connection.disconnect();
                }
            }
            chosenHost = null;
            try {
                order = reachable();
            } catch (java.io.IOException error) {
                last = error;
                break;
            }
        }
        throw last == null ? new java.io.IOException("no backend") : last;
    }

    private static String get(String path) throws Exception {
        return get(path, GET_READ_MS);
    }

    private static String get(String path, int readMs) throws Exception {
        java.io.IOException last = null;
        String first = chosenHost;
        String[] order = first == null ? reachable() : new String[]{first};
        for (String host : order) {
            HttpURLConnection connection = (HttpURLConnection) new URL(host + path).openConnection();
            connection.setConnectTimeout(CONNECT_MS);
            connection.setReadTimeout(readMs);
            connection.setRequestMethod("GET");
            try {
                String body = read(connection);
                chosenHost = host;
                return body;
            } catch (java.io.IOException error) {
                last = error;
                chosenHost = null;
                connection.disconnect();
            }
        }
        if (first != null) {
            chosenHost = null;
            return get(path, readMs);
        }
        throw last == null ? new java.io.IOException("no backend") : last;
    }

    private static String[] reachable() throws java.io.IOException {
        ExecutorService pool = Executors.newFixedThreadPool(HOSTS.length);
        try {
            List<Future<String>> checks = new ArrayList<>();
            for (String host : HOSTS) {
                checks.add(pool.submit(() -> probe(host) ? host : null));
            }
            List<String> open = new ArrayList<>();
            for (Future<String> check : checks) {
                try {
                    String host = check.get(CONNECT_MS + 800L, TimeUnit.MILLISECONDS);
                    if (host != null) {
                        open.add(host);
                    }
                } catch (Exception ignored) {
                }
            }
            if (open.isEmpty()) {
                throw new java.io.IOException("no backend");
            }
            return open.toArray(new String[0]);
        } finally {
            pool.shutdownNow();
        }
    }

    private static boolean probe(String host) {
        HttpURLConnection connection = null;
        try {
            connection = (HttpURLConnection) new URL(host + "/health").openConnection();
            connection.setConnectTimeout(CONNECT_MS);
            connection.setReadTimeout(2000);
            connection.setRequestMethod("GET");
            return connection.getResponseCode() > 0;
        } catch (Exception ignored) {
            return false;
        } finally {
            if (connection != null) {
                connection.disconnect();
            }
        }
    }

    private static String read(HttpURLConnection connection) throws Exception {
        try (InputStream input = connection.getResponseCode() >= 400
                ? connection.getErrorStream()
                : connection.getInputStream()) {
            if (input == null) {
                return "";
            }
            ByteArrayOutputStream output = new ByteArrayOutputStream();
            byte[] buffer = new byte[4096];
            int count;
            while ((count = input.read(buffer)) != -1) {
                output.write(buffer, 0, count);
            }
            return output.toString(StandardCharsets.UTF_8.name());
        } finally {
            connection.disconnect();
        }
    }

    private static List<Offer> readOffers(String raw) throws Exception {
        return offersFrom(new JSONObject(raw));
    }

    private static List<String> warningsFrom(JSONObject body) {
        List<String> warnings = new ArrayList<>();
        JSONArray array = body.optJSONArray("warnings");
        if (array == null) {
            return warnings;
        }
        for (int i = 0; i < array.length(); i++) {
            String code = array.optString(i);
            if (!code.isEmpty()) {
                warnings.add(code);
            }
        }
        return warnings;
    }

    private static String calories(JSONObject data, String key) {
        return data.isNull(key) ? "" : data.optInt(key) + " ккал";
    }

    private static String descriptionOf(JSONObject dish) {
        if (!dish.has("description") || dish.isNull("description")) {
            return "";
        }
        return Dish.cleanDescription(dish.optString("description", ""));
    }

    private static List<Offer> offersFrom(JSONObject body) {
        List<Offer> offers = new ArrayList<>();
        JSONArray array = body.optJSONArray("offers");
        if (array == null) {
            return offers;
        }
        for (int i = 0; i < array.length(); i++) {
            JSONObject item = array.optJSONObject(i);
            if (item == null) {
                continue;
            }
            Integer distance = item.has("distanceMeters") && !item.isNull("distanceMeters")
                    ? item.optInt("distanceMeters")
                    : null;
            String travel = item.optString("travelTime");
            if (travel == null || travel.isEmpty()) {
                travel = Offer.walkTime(distance);
            }
            Offer offer = new Offer(item.optString("name"), travel, distance);
            JSONArray sets = item.optJSONArray("sets");
            if (sets != null) {
                for (int j = 0; j < sets.length(); j++) {
                    JSONObject set = sets.optJSONObject(j);
                    if (set == null) continue;
                    JSONArray parts = set.optJSONArray("items");
                    if (parts == null || parts.length() < 2) continue;
                    List<String> names = new ArrayList<>();
                    for (int k = 0; k < parts.length(); k++) {
                        JSONObject part = parts.optJSONObject(k);
                        if (part != null) {
                            names.add(part.optString("name"));
                            MenuDb.remember(offer.name, part.optString("name"), item.optLong("restaurant_id"), part.optLong("dish_id"));
                        }
                    }
                    String title = android.text.TextUtils.join(" + ", names);
                    Dish packed = new Dish(title, "", set.optInt("satiety", -1),
                            set.optLong("total_price_kop"), calories(set, "total_calories"), false);
                    packed.parts.addAll(names);
                    offer.dishes.add(packed);
                }
            }
            JSONArray dishes = item.optJSONArray("dishes");
            if (dishes != null) {
                for (int j = 0; j < dishes.length(); j++) {
                    JSONObject dish = dishes.optJSONObject(j);
                    if (dish == null) {
                        continue;
                    }
                    MenuDb.remember(offer.name, dish.optString("name"), item.optLong("restaurant_id"), dish.optLong("dish_id"));
                    offer.dishes.add(new Dish(
                            dish.optString("name"),
                            descriptionOf(dish),
                            dish.optInt("satiety", -1),
                            dish.optLong("price_kop"),
                            calories(dish, "calories"),
                            false
                    ));
                }
            }
            if (!offer.dishes.isEmpty()) {
                offers.add(offer);
            }
        }
        return offers;
    }
}
