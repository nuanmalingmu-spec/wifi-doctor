WiFi Doctor — Browser Edition

This is the public static site for Netlify. It runs in the visitor's browser and does not require Python, an account, or a local server.

Deploy: connect the GitHub repository to Netlify. The root netlify.toml publishes this netlify-site folder. Share the resulting Netlify URL.

The connection check makes several small no-cors HTTPS requests to Cloudflare's public trace endpoint and measures browser request duration. This is an HTTP response-time estimate, not ICMP ping and not a router test. The speed-test button opens Cloudflare's official browser speed test in a new tab.

Browser limitations: a normal web page cannot read Wi-Fi signal strength, SSID, router gateway, Windows adapter state, or OS DNS settings. Use the original local Windows app for deeper checks on a Windows computer.

Privacy: WiFi Doctor does not store results or send them to its own server. The check sends small requests to Cloudflare. The official speed test is operated by Cloudflare and has its own privacy practices.
