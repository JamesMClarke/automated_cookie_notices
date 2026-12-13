// Lighthouse config for mobile runs (--device mobile/both). Matches the
// default Playwright "Pixel 7" profile in devices.py; desktop runs use
// custom-config.mjs.
export default {
    extends: 'lighthouse:default',
    settings: {
      maxWaitForFcp: 30 * 1000,
      maxWaitForLoad: 50 * 1000,
      formFactor: 'mobile',
      onlyCategories: ['accessibility'],
      ignoreStatusCode: true,
      screenEmulation: {
        mobile: true,
        width: 412,
        height: 839,
        deviceScaleFactor: 2.625,
        disabled: false,
      },
      emulatedUserAgent: "Mozilla/5.0 (Linux; Android 14; Pixel 7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/145.0.0.0 Mobile Safari/537.36",
    },
  };
