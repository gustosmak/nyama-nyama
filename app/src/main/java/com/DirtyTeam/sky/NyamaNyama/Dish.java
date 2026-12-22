package com.DirtyTeam.sky.NyamaNyama;

import java.util.ArrayList;
import java.util.List;

public final class Dish {

    public final String name;
    public final String satiety;
    public final int satietyLevel;
    public final int price;
    public final long priceKop;
    public String priceText() {
        return java.math.BigDecimal.valueOf(priceKop, 2).stripTrailingZeros().toPlainString().replace('.', ',') + " ₽";
    }
    public final String calories;
    public final boolean generated;
    public final List<String> parts = new ArrayList<>();

    public Dish(String name, String satiety, int satietyLevel, int price, String calories) {
        this(name, satiety, satietyLevel, price, calories, false);
    }

    public Dish(
            String name,
            String satiety,
            int satietyLevel,
            int price,
            String calories,
            boolean generated
    ) {
        this(name, satiety, satietyLevel, price * 100L, calories, generated);
    }

    public Dish(String name, String satiety, int satietyLevel, long priceKop, String calories, boolean generated) {
        this.name = name;
        this.satiety = cleanDescription(satiety);
        this.satietyLevel = satietyLevel;
        this.priceKop = priceKop;
        this.price = (int)((priceKop + 99) / 100);
        this.calories = calories;
        this.generated = generated;
    }

    public boolean hasDescription() {
        return satiety != null && !satiety.isEmpty();
    }

    public boolean isSet() {
        return parts.size() >= 2;
    }

    static String cleanDescription(String value) {
        if (value == null) {
            return "";
        }
        String text = value.trim();
        if (text.isEmpty() || "null".equalsIgnoreCase(text)) {
            return "";
        }
        return text;
    }
}
