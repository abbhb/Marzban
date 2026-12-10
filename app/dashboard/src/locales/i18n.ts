import { joinPaths } from "@remix-run/router";

import dayjs from "dayjs";
import i18n from "i18next";
import LanguageDetector from "i18next-browser-languagedetector";
import HttpApi from "i18next-http-backend";
import { initReactI18next } from "react-i18next";

const syncDocumentLanguage = (lng: string) => {
    document.documentElement.lang = lng;
    document.documentElement.dir = i18n.dir(lng);
};

declare module "i18next" {
    interface CustomTypeOptions {
        returnNull: false;
    }
}

export const i18nReady = new Promise<void>((resolve, reject) => {
    i18n
        .use(LanguageDetector)
        .use(initReactI18next)
        .use(HttpApi)
        .init(
        {
            debug: import.meta.env.NODE_ENV === "development",
            returnNull: false,
            fallbackLng: "en",
            interpolation: {
                escapeValue: false,
            },
            react: {
                useSuspense: false,
            },
            load: "languageOnly",
            detection: {
                caches: ["localStorage", "sessionStorage", "cookie"],
            },
            backend: {
                loadPath: joinPaths([
                    import.meta.env.BASE_URL,
                    `statics/locales/{{lng}}.json`,
                ]),
                // Locale paths stay stable across builds. Use their content
                // version so the UI and translation changes arrive together.
                queryStringParams: {
                    v: __LOCALE_ASSET_VERSION__,
                },
            },
        },
        function (err) {
            dayjs.locale(i18n.language);
            syncDocumentLanguage(i18n.language);
            if (err) reject(err);
            else resolve();
        }
    );
});

i18n.on("languageChanged", (lng) => {
    dayjs.locale(lng);
    syncDocumentLanguage(lng);
});

export default i18n;
