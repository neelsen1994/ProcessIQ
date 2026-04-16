import React, { createContext, useContext, useState, useCallback, useMemo } from "react";
import { translations } from "./translations";

const STORAGE_KEY = "kinchi.lang";
const DEFAULT_LANG = "de";

const LanguageContext = createContext({
  language: DEFAULT_LANG,
  setLanguage: () => {},
  t: (k) => k,
});

export function LanguageProvider({ children }) {
  const [language, setLanguageState] = useState(() => {
    try {
      const saved = localStorage.getItem(STORAGE_KEY);
      if (saved === "en" || saved === "de") return saved;
    } catch {}
    return DEFAULT_LANG;
  });

  const setLanguage = useCallback((lang) => {
    if (lang !== "en" && lang !== "de") return;
    try { localStorage.setItem(STORAGE_KEY, lang); } catch {}
    setLanguageState(lang);
  }, []);

  const t = useCallback(
    (key) => {
      const bundle = translations[language] || translations[DEFAULT_LANG];
      return bundle[key] ?? translations[DEFAULT_LANG][key] ?? key;
    },
    [language]
  );

  const value = useMemo(() => ({ language, setLanguage, t }), [language, setLanguage, t]);
  return <LanguageContext.Provider value={value}>{children}</LanguageContext.Provider>;
}

export function useLanguage() {
  return useContext(LanguageContext);
}
