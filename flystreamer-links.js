window.FLYSTREAMER_CONFIG = window.FLYSTREAMER_CONFIG || {
  destinationUrl: "" // Set to an owner-approved public HTTPS URL before enabling outbound links.
};

(function () {
  "use strict";

  const rawUrl = window.FLYSTREAMER_CONFIG.destinationUrl;
  const links = document.querySelectorAll("[data-flystreamer-link]");
  const unavailableMessages = document.querySelectorAll("[data-flystreamer-unavailable]");
  let destinationUrl = "";

  if (rawUrl) {
    try {
      const url = new URL(rawUrl);
      const isPrivateHost =
        /(^|\.)localhost$/i.test(url.hostname) ||
        /\.local$/i.test(url.hostname) ||
        url.hostname === "[::1]" ||
        /^(127\.|10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.)/.test(url.hostname);

      if (url.protocol === "https:" && url.hostname && !url.username && !url.password && !isPrivateHost) {
        destinationUrl = url.href;
      } else {
        console.error("FLYSTREAMER_CONFIG.destinationUrl must be a public HTTPS URL.");
      }
    } catch (error) {
      console.error("FLYSTREAMER_CONFIG.destinationUrl is not a valid URL.", error);
    }
  }

  links.forEach((link) => {
    if (destinationUrl) {
      link.href = destinationUrl;
      link.hidden = false;
    }
  });

  if (destinationUrl) {
    unavailableMessages.forEach((message) => {
      message.hidden = true;
    });
  }
})();
