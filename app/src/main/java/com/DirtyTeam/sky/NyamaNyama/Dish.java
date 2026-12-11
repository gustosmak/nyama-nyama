package com.DirtyTeam.sky.NyamaNyama;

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
        this.satiety = satiety;
        this.satietyLevel = satietyLevel;
        this.priceKop = priceKop;
        this.price = (int)((priceKop + 99) / 100);
        this.calories = calories;
        this.generated = generated;
    }
}
