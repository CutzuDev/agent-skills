const WIN11_UA =
  "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/159.0.0.0 Safari/537.36 Edg/159.0.0.0";

async function initPage({ page }) {
  const cdp = await page.context().newCDPSession(page);
  await cdp.send("Emulation.setUserAgentOverride", {
    userAgent: WIN11_UA,
    acceptLanguage: "en-US,en;q=0.9",
    platform: "Win32",
    userAgentMetadata: {
      brands: [
        { brand: "Chromium", version: "159" },
        { brand: "Microsoft Edge", version: "159" },
        { brand: "Not?A_Brand", version: "24" },
      ],
      fullVersionList: [
        { brand: "Chromium", version: "159.0.4402.78" },
        { brand: "Microsoft Edge", version: "159.0.4402.78" },
        { brand: "Not?A_Brand", version: "24.0.0.0" },
      ],
      fullVersion: "159.0.4402.78",
      platform: "Windows",
      platformVersion: "19.0.0",
      architecture: "x86",
      bitness: "64",
      model: "",
      mobile: false,
      wow64: false,
    },
  });
  await page.setViewportSize({ width: 1920, height: 1080 });
}

module.exports = initPage;
