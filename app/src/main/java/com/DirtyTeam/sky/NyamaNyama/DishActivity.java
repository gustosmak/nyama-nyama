package com.DirtyTeam.sky.NyamaNyama;

import android.content.Context;
import android.content.Intent;
import android.content.res.ColorStateList;
import android.graphics.Color;
import android.graphics.Typeface;
import android.os.Bundle;
import android.view.LayoutInflater;
import android.view.View;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.TextView;

import androidx.activity.EdgeToEdge;
import androidx.appcompat.app.AppCompatActivity;
import androidx.core.content.ContextCompat;
import androidx.core.graphics.Insets;
import androidx.core.view.ViewCompat;
import androidx.core.view.WindowInsetsCompat;

import com.google.android.material.snackbar.Snackbar;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

public class DishActivity extends AppCompatActivity {

    public static final String EXTRA_RESTAURANT = "restaurant";
    public static final String EXTRA_NAME = "name";
    public static final String EXTRA_SATIETY = "satiety";
    public static final String EXTRA_LEVEL = "level";
    public static final String EXTRA_PRICE = "price";
    public static final String EXTRA_CALORIES = "calories";
    public static final String EXTRA_PARTS = "parts";

    private String restaurant;
    private String dishName;
    private boolean liked;
    private boolean history;
    private boolean hidden;

    public static void open(Context context, String restaurant, Dish dish) {
        Intent intent = new Intent(context, DishActivity.class);
        intent.putExtra(EXTRA_RESTAURANT, restaurant);
        intent.putExtra(EXTRA_NAME, dish.name);
        intent.putExtra(EXTRA_SATIETY, dish.satiety);
        intent.putExtra(EXTRA_LEVEL, dish.satietyLevel);
        intent.putExtra(EXTRA_PRICE, dish.price);
        intent.putExtra("price_label", dish.priceText());
        intent.putExtra(EXTRA_CALORIES, dish.calories);
        if (dish.isSet()) {
            intent.putStringArrayListExtra(EXTRA_PARTS, new ArrayList<>(dish.parts));
        }
        context.startActivity(intent);
    }

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        EdgeToEdge.enable(this);
        setContentView(R.layout.activity_dish);
        ViewCompat.setOnApplyWindowInsetsListener(findViewById(R.id.dish_root), (v, insets) -> {
            Insets systemBars = insets.getInsets(WindowInsetsCompat.Type.systemBars());
            v.setPadding(systemBars.left, systemBars.top, systemBars.right, systemBars.bottom);
            return insets;
        });
        findViewById(R.id.dish_back).setOnClickListener(v -> finish());

        restaurant = textExtra(EXTRA_RESTAURANT);
        dishName = textExtra(EXTRA_NAME);
        int price = getIntent().getIntExtra(EXTRA_PRICE, 0);
        liked = UserPrefs.isLiked(this, restaurant, dishName);
        history = UserPrefs.isInHistory(this, restaurant, dishName);
        hidden = UserPrefs.isHidden(this, restaurant, dishName);

        Typeface bold = AppFonts.montserratBold(this);
        Typeface regular = AppFonts.montserratRegular(this);
        TextView restaurantView = findViewById(R.id.dish_restaurant);
        TextView title = findViewById(R.id.dish_title);
        TextView satiety = findViewById(R.id.dish_satiety);
        TextView level = findViewById(R.id.dish_level);
        TextView priceView = findViewById(R.id.dish_price);
        TextView calories = findViewById(R.id.dish_calories);
        TextView segmentsLabel = findViewById(R.id.dish_segments_label);
        TagFlowLayout segments = findViewById(R.id.dish_segments);
        TextView sectionsLabel = findViewById(R.id.dish_sections_label);
        TextView sections = findViewById(R.id.dish_sections);
        TextView partsLabel = findViewById(R.id.dish_parts_label);
        LinearLayout partsList = findViewById(R.id.dish_parts);
        restaurantView.setTypeface(regular);
        title.setTypeface(bold);
        satiety.setTypeface(regular);
        level.setTypeface(bold);
        priceView.setTypeface(bold);
        calories.setTypeface(bold);
        segmentsLabel.setTypeface(bold);
        sectionsLabel.setTypeface(bold);
        sections.setTypeface(regular);
        partsLabel.setTypeface(bold);

        restaurantView.setText(restaurant);
        title.setText(dishName);
        String description = Dish.cleanDescription(textExtra(EXTRA_SATIETY));
        if (description.isEmpty()) {
            satiety.setVisibility(View.GONE);
        } else {
            satiety.setText(description);
        }
        level.setText(getString(R.string.dish_satiety_level, getIntent().getIntExtra(EXTRA_LEVEL, 0)));
        if (getIntent().getIntExtra(EXTRA_LEVEL, -1) < 0) level.setVisibility(View.GONE);
        priceView.setText(textExtra("price_label"));
        calories.setText(textExtra(EXTRA_CALORIES));

        List<BudgetCategory> categories = DishStyle.categories(this);
        int padH = Math.round(14 * getResources().getDisplayMetrics().density);
        int padV = Math.round(8 * getResources().getDisplayMetrics().density);
        for (BudgetCategory category : DishStyle.segments(price, categories)) {
            TextView chip = new TextView(this);
            String name = category.name == null || category.name.isEmpty()
                    ? String.valueOf(category.amount)
                    : category.name;
            chip.setText(name + "  " + category.amount + " \u20BD");
            chip.setTextColor(Color.WHITE);
            chip.setTypeface(bold);
            chip.setTextSize(14);
            chip.setPadding(padH, padV, padH, padV);
            chip.setBackground(DishStyle.bubble(chip, category.color));
            segments.addView(chip);
        }
        ArrayList<String> parts = getIntent().getStringArrayListExtra(EXTRA_PARTS);
        if (parts != null && parts.size() >= 2) {
            sectionsLabel.setVisibility(View.GONE);
            sections.setVisibility(View.GONE);
            partsLabel.setVisibility(View.VISIBLE);
            partsList.setVisibility(View.VISIBLE);
            showSetParts(partsList, parts, categories, bold, regular);
        } else {
            sections.setBackground(DishStyle.bubble(sections, DishStyle.COLOR_MUTED, 24f));
            new Thread(() -> {
                StringBuilder names = new StringBuilder();
                for (String section : MenuDb.sections(restaurant, dishName)) {
                    if (names.length() > 0) {
                        names.append(", ");
                    }
                    names.append(section);
                }
                String text = names.toString();
                runOnUiThread(() -> sections.setText(text));
            }).start();
        }

        findViewById(R.id.dish_like_button).setOnClickListener(v -> {
            liked = !liked;
            if (liked) {
                hidden = false;
            }
            UserPrefs.setLiked(this, restaurant, dishName, liked);
            paintMarks();
        });
        findViewById(R.id.dish_history_button).setOnClickListener(v -> {
            history = !history;
            UserPrefs.setInHistory(this, restaurant, dishName, history);
            paintMarks();
            if (history) {
                showHint(R.string.history_added);
            }
        });
        findViewById(R.id.dish_hide_button).setOnClickListener(v -> {
            hidden = !hidden;
            if (hidden) {
                liked = false;
            }
            UserPrefs.setHidden(this, restaurant, dishName, hidden);
            paintMarks();
            if (hidden) {
                showHint(R.string.hidden_added);
            }
        });
        paintMarks();
    }

    private void paintMarks() {
        paintMark(
                findViewById(R.id.dish_like_button),
                findViewById(R.id.dish_like_icon),
                liked,
                DishStyle.COLOR_LIKE
        );
        paintMark(
                findViewById(R.id.dish_history_button),
                findViewById(R.id.dish_history_icon),
                history,
                DishStyle.COLOR_HISTORY
        );
        paintMark(
                findViewById(R.id.dish_hide_button),
                findViewById(R.id.dish_hide_icon),
                hidden,
                DishStyle.COLOR_HIDE
        );
    }

    private void paintMark(View button, ImageView icon, boolean on, int color) {
        int shown = on ? color : DishStyle.COLOR_MUTED;
        button.setBackground(DishStyle.bubble(button, shown, 24f));
        icon.setImageTintList(ColorStateList.valueOf(shown));
    }

    private void showHint(int message) {
        Snackbar snackbar = Snackbar.make(
                findViewById(R.id.dish_root),
                message,
                Snackbar.LENGTH_SHORT
        );
        snackbar.setBackgroundTint(ContextCompat.getColor(this, R.color.nyama_orange));
        snackbar.setTextColor(ContextCompat.getColor(this, R.color.black));
        TextView text = snackbar.getView().findViewById(com.google.android.material.R.id.snackbar_text);
        text.setTextSize(13);
        text.setTypeface(AppFonts.montserratRegular(this));
        snackbar.show();
    }

    private void showSetParts(
            LinearLayout list,
            List<String> parts,
            List<BudgetCategory> categories,
            Typeface bold,
            Typeface regular
    ) {
        bindPartCards(list, namedParts(parts, null), categories, bold, regular);
        new Thread(() -> {
            Map<String, Dish> byName = new LinkedHashMap<>();
            for (Offer offer : OffersRepository.load(restaurant)) {
                for (Dish dish : offer.dishes) {
                    if (!byName.containsKey(dish.name)) {
                        byName.put(dish.name, dish);
                    }
                }
            }
            List<Dish> items = namedParts(parts, byName);
            runOnUiThread(() -> bindPartCards(list, items, categories, bold, regular));
        }).start();
    }

    private static List<Dish> namedParts(List<String> parts, Map<String, Dish> byName) {
        List<Dish> items = new ArrayList<>();
        for (String part : parts) {
            Dish found = byName == null ? null : byName.get(part);
            items.add(found != null ? found : new Dish(part, "", -1, 0, ""));
        }
        return items;
    }

    private void bindPartCards(
            LinearLayout list,
            List<Dish> items,
            List<BudgetCategory> categories,
            Typeface bold,
            Typeface regular
    ) {
        LayoutInflater inflater = LayoutInflater.from(this);
        list.removeAllViews();
        for (Dish dish : items) {
            View row = inflater.inflate(R.layout.item_offer_dish, list, false);
            DishRow.bind(row, restaurant, dish, categories, bold, regular);
            list.addView(row);
        }
    }

    private String textExtra(String key) {
        String value = getIntent().getStringExtra(key);
        return value == null ? "" : value;
    }
}
