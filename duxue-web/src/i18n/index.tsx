import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from 'react';
import {
  getActiveLocale,
  LOCALE_STORAGE_KEY,
  translate,
  type MessageKey,
  type SupportedLocale,
} from './messages';

type I18nContextValue = {
  locale: SupportedLocale;
  isEn: boolean;
  setLocale: (next: SupportedLocale) => void;
  toggleLocale: () => void;
  t: (key: MessageKey) => string;
  pick: <T>(zh: T, en: T) => T;
};

const I18nContext = createContext<I18nContextValue>({
  locale: 'zh-CN',
  isEn: false,
  setLocale: () => {},
  toggleLocale: () => {},
  t: (key) => translate('zh-CN', key),
  pick: (zh) => zh,
});

export function I18nProvider({ children }: { children: ReactNode }) {
  const [locale, setLocaleState] = useState<SupportedLocale>('zh-CN');

  useEffect(() => {
    const initial = getActiveLocale();
    setLocaleState(initial);
    document.documentElement.lang = initial;
  }, []);

  const setLocale = useCallback((next: SupportedLocale) => {
    setLocaleState(next);
    if (typeof document !== 'undefined') {
      document.documentElement.lang = next;
    }
    try {
      window.localStorage.setItem(LOCALE_STORAGE_KEY, next);
    } catch {
      /* ignore storage errors */
    }
  }, []);

  const toggleLocale = useCallback(() => {
    setLocale(locale === 'zh-CN' ? 'en-US' : 'zh-CN');
  }, [locale, setLocale]);

  const value = useMemo<I18nContextValue>(
    () => ({
      locale,
      isEn: locale === 'en-US',
      setLocale,
      toggleLocale,
      t: (key) => translate(locale, key),
      pick: <T,>(zh: T, en: T): T => (locale === 'en-US' ? en : zh),
    }),
    [locale, setLocale, toggleLocale],
  );

  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>;
}

export function useI18n() {
  return useContext(I18nContext);
}

export function LanguageToggle({ className }: { className?: string }) {
  const { locale, toggleLocale, t } = useI18n();
  return (
    <button
      type="button"
      className={className || 'lang-toggle'}
      aria-label={t('toggleLanguageAria')}
      onClick={toggleLocale}
      style={{
        fontSize: 12,
        padding: '4px 10px',
        borderRadius: 999,
        border: '1px solid currentColor',
        background: 'transparent',
        cursor: 'pointer',
        opacity: 0.85,
      }}
    >
      {locale === 'zh-CN' ? 'EN' : '中文'}
    </button>
  );
}
