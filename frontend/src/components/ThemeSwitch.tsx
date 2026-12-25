import { useState } from "react";
import { useTranslation } from "react-i18next";

import { THEMES, chooseTheme, storedTheme, type Theme } from "../lib/theme";

/** Light or dark screens, kept on this device; next to the language choice. */
export default function ThemeSwitch() {
  const { t } = useTranslation();
  const [theme, setTheme] = useState<Theme>(storedTheme);
  return (
    <label className="language-switch">
      {t("layout.theme")}
      <select
        value={theme}
        onChange={(e) => {
          const next = e.target.value as Theme;
          chooseTheme(next);
          setTheme(next);
        }}
      >
        {THEMES.map((name) => (
          <option key={name} value={name}>
            {t(`layout.themes.${name}`)}
          </option>
        ))}
      </select>
    </label>
  );
}
