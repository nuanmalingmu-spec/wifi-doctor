# WiFi Doctor

A lightweight, local-first network diagnostic dashboard for Windows 10/11. It helps narrow down whether a slow or interrupted connection is associated with the local adapter, router/gateway, DNS resolution, or external connectivity.

**WiFi Doctor reports evidence and likely causes; it does not claim to identify every root cause with certainty.**

## Features

- Gateway and internet reachability checks
- Ping latency, jitter, and ICMP response-rate estimates
- DNS resolution timing
- TCP/443 reachability fallback
- Adapter status, reported link speed, and Wi-Fi signal quality (Windows Native WLAN API)
- Optional download/upload speed test (Cloudflare)
- Periodic monitoring every 15 seconds
- Local SQLite history and JSON export
- Japanese dashboard, responsive layout
- Python standard library only; no pip dependencies

## Requirements

- Windows 10 or Windows 11
- Python 3.10+
- PowerShell (included with Windows)
- Internet access for external connectivity and speed tests

## Run

1. Download or clone this repository.
2. Open PowerShell in the project folder.
3. Double-click start.bat to start the local server and open the dashboard.
4. Or run python app.py in PowerShell and open http://127.0.0.1:8765 manually.
5. Press Ctrl+C in the server terminal to stop it.

The server binds to 127.0.0.1 only. It is not exposed to other devices on your network.

## What the checks mean

| Check | What it measures | What a failure may indicate |
|---|---|---|
| Adapter | Windows reports a physical adapter as Up | Disabled adapter, disconnected cable, or Wi-Fi disconnection |
| Gateway ping | Round-trip time to the default gateway | Local Wi-Fi/LAN issue, router load, or ICMP filtering |
| Internet ping | ICMP replies from two public IP targets | Upstream connectivity, routing, congestion, or ICMP filtering |
| DNS | Resolving example.com through the system resolver | DNS resolver or local name-resolution issue |
| TCP 443 | Opening a TCP connection to a public endpoint | External connectivity or filtering issue |
| Speed test | HTTP download/upload transfer rate | Approximate throughput at that moment |

### Important limitations

- Some routers, networks, and public services deprioritize or block ICMP. A failed ping alone does not prove that the internet is down. The dashboard labels this as a Ping response-rate issue, not confirmed application-traffic loss.
- Link speed is the adapter's reported negotiated link rate, not a measurement of actual internet throughput.
- A short test can miss intermittent faults. Use monitoring while the problem is happening.
- A high gateway ping can suggest a local Wi-Fi/LAN problem, but it is not proof of interference.
- The speed test sends test traffic to Cloudflare. It runs only when the user presses the speed-test button.
- Wi-Fi signal quality is reported as a Windows percentage, not a calibrated dBm measurement. Channel congestion is not currently measured.
- No settings are changed, no networks are scanned, and no packet contents are captured.

## Privacy

- The dashboard is served from localhost and does not accept remote network connections.
- Diagnostic history is stored in history.sqlite3 on this computer.
- History stores timestamps and summarized measurements, not SSIDs, MAC addresses, or raw packet data.
- The live dashboard displays adapter names, gateway IP, and DNS server IPs locally.
- Speed-test traffic goes to Cloudflare only when the user explicitly starts the test.
- Do not publish your local history.sqlite3 or diagnostic screenshots if they contain private network details.

## Development

Run the built-in Python syntax check:

~~~powershell
python -m py_compile app.py
~~~

Run unit tests:

~~~powershell
python -m unittest discover -s tests -v
~~~

## Project layout

~~~text
WiFiDoctor/
├── app.py
├── index.html
├── tests/
│   └── test_app.py
├── .gitignore
├── LICENSE
└── README.md
~~~

## License

MIT. See LICENSE.


## Public browser edition (Netlify)

The `netlify-site/` directory is a separate static edition intended for friends to use from Chrome, Edge, Safari, or mobile browsers. It does not require Python or a local server. Netlify is configured by `netlify.toml` to publish `netlify-site/`.

The browser edition measures reachability/latency to Cloudflare and offers an optional user-initiated speed test. It cannot read the visitor's Wi-Fi signal strength, SSID, router gateway, Windows adapter state, or OS DNS configuration; browsers intentionally block those capabilities. The original `app.py` remains the deeper Windows-only local diagnostic.

Deploy by connecting this repository to Netlify, or upload the `netlify-site/` folder using Netlify Drop. The visitor's diagnostic results are processed in their browser and are not stored by WiFi Doctor. Speed-test traffic is sent to Cloudflare only after the visitor presses the speed-test button.

The public browser edition checks HTTPS response timing against Cloudflare's trace endpoint. Its speed-test button opens Cloudflare's official speed test in a new tab rather than embedding a private API endpoint.
