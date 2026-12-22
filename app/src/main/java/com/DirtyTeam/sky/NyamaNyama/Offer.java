package com.DirtyTeam.sky.NyamaNyama;

import java.util.ArrayList;
import java.util.List;

public final class Offer {

    public final String name;
    public final String travelTime;
    public final Integer distanceMeters;
    public final List<Dish> dishes = new ArrayList<>();

    public Offer(String name, String travelTime) {
        this(name, travelTime, null);
    }

    public Offer(String name, String travelTime, Integer distanceMeters) {
        this.name = name;
        this.travelTime = travelTime;
        this.distanceMeters = distanceMeters;
    }

    public static String walkTime(Integer meters) {
        if (meters == null || meters < 0) {
            return "";
        }
        int minutes = Math.max(1, (int) Math.round(meters / 1000.0 / 5.0 * 60.0));
        return minutes + " \u043c\u0438\u043d";
    }
}
