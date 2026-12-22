package com.DirtyTeam.sky.NyamaNyama;

import java.util.ArrayList;
import java.util.List;

final class MenuDb {

    private MenuDb() {
    }

    private static final android.util.LruCache<String, long[]> knownIds = new android.util.LruCache<>(2048);

    static void remember(String restaurant, String name, long restaurantId, long dishId) {
        if (restaurantId > 0 && dishId > 0) {
            knownIds.put(restaurant + "\n" + name, new long[]{restaurantId, dishId});
        }
    }

    static long[] ids(String restaurant, String dish) {
        long[] value = knownIds.get(restaurant + "\n" + dish);
        return value == null ? new long[]{0L, 0L} : value.clone();
    }

    static List<Offer> offers() {
        try {
            return AgentClient.menu();
        } catch (Exception ignored) {
            return new ArrayList<>();
        }
    }

    static List<Offer> offers(String restaurant) {
        try {
            return AgentClient.menu(restaurant);
        } catch (Exception ignored) {
            return new ArrayList<>();
        }
    }

    static List<String> sections(String restaurant, String dish) {
        try {
            return AgentClient.sections(restaurant, dish);
        } catch (Exception ignored) {
            return new ArrayList<>();
        }
    }
}
