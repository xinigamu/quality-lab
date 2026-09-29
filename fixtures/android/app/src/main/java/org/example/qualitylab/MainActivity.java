package org.example.qualitylab;

import android.app.Activity;
import android.os.Bundle;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.TextView;

/** Deliberately defective / fixed APK pair, strictly for platform acceptance tests. */
public class MainActivity extends Activity {
    private LinearLayout root;

    @Override public void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        home();
    }

    private void page(String title) {
        root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setPadding(32, 96, 32, 48);
        root.setFitsSystemWindows(true);
        TextView heading = new TextView(this);
        heading.setId(R.id.title);
        heading.setText(title);
        heading.setTextSize(26);
        root.addView(heading);
        setContentView(root);
    }

    private Button button(int id, String text) {
        Button button = new Button(this);
        button.setId(id);
        button.setText(text);
        root.addView(button);
        return button;
    }

    private void home() {
        page("My notes");
        button(R.id.add, "New note").setOnClickListener(view -> edit());
        button(R.id.details, "Details").setOnClickListener(view -> {
            if (!BuildConfig.FIXED) throw new IllegalStateException("Deliberate fixture detail crash");
            page("Details");
        });
    }

    private void edit() {
        page("Edit note");
        EditText input = new EditText(this);
        input.setId(R.id.input);
        input.setHint("Write a note");
        root.addView(input);
        button(R.id.save, "Save").setOnClickListener(view -> {
            if (BuildConfig.FIXED) {
                getPreferences(MODE_PRIVATE).edit().putString("note", input.getText().toString()).apply();
                page("Saved");
            } else {
                // Deliberate non-crashing defect: silently discard content and return home.
                home();
            }
        });
    }
}
