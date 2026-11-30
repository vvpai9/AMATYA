# AMATYA — API Keys & Integrations Setup Guide

This guide explains how to obtain, configure, and verify API keys and optional integrations in AMATYA.

> **Security Note:** Never commit `config/api_keys.json` or paste real keys into Git. `config/api_keys.json` is listed in `.gitignore`. Use [config/api_keys.example.json](../../config/api_keys.example.json) as a reference template.

---

## Quick Overview

| Service | Required? | `config/api_keys.json` Key(s) | Environment Variable(s) | Free / Local Fallback |
|---|---|---|---|---|
| **Gemini (Core LLM & Live Voice)** | **Yes** | `gemini_api_key` / `gemini_api_keys` | `GEMINI_API_KEY` | Local Ollama / OpenAI-compatible pipeline |
| **Google Maps** | Optional | `google_maps_api_key` | `GOOGLE_MAPS_API_KEY` | None (requires key for Places/Directions/Geocoding) |
| **AI Trading** | Optional | `alpha_vantage_api_key`, `finnhub_api_key`, `binance_api_key` | `ALPHA_VANTAGE_API_KEY`, `FINNHUB_API_KEY`, `BINANCE_API_KEY` | Free Yahoo Finance / CoinGecko / Binance public endpoints |
| **Travel Booking** | Optional | `amadeus_api_key`, `amadeus_api_secret`, `rapidapi_travel_key` | `AMADEUS_API_KEY`, `AMADEUS_API_SECRET`, `RAPIDAPI_TRAVEL_KEY` | Direct Google Flights / Skyscanner / IRCTC / RedBus search links |
| **WhatsApp Connector** | Optional | `whatsapp_phone_id`, `whatsapp_access_token`, `whatsapp_default_recipient` | `WHATSAPP_PHONE_ID`, `WHATSAPP_ACCESS_TOKEN`, `WHATSAPP_DEFAULT_RECIPIENT` | **Recommended:** Local WhatsApp Web (`web.whatsapp.com`) — zero API keys |
| **Specialist Intelligence** | Optional | `specialist_api_key` | `SPECIALIST_API_KEY` | Automatically reuses `gemini_api_key` |
| **AgentRing (Phone VoIP)** | Optional | Stored in `~/.agentring/` | `AGENTRING_RELAY_URL`, `AGENTRING_API_KEY` | KDE Connect (LAN) & Ntfy.sh (`ntfy_topic`) |

---

## 1. Gemini API Key (Core Voice, Reasoning & Browser Use)

1. Visit **Google AI Studio**: https://aistudio.google.com/apikey
2. Click **Create API key** and copy the key (`AIza...`).
3. Save it in AMATYA's Setup UI or via Python:
   ```bash
   python -c "from memory.config_manager import save_api_keys; save_api_keys('YOUR_GEMINI_KEY')"
   ```
   - This key also powers **Specialist Intelligence** and **Browser Use** (`browser_use_agent`) automatically.

---

## 2. Google Maps (`google_maps_api_key`)

Used by `actions/google_maps.py` for geocoding, nearby places, directions, and traffic ETA.

1. Open **Google Cloud Console**: https://console.cloud.google.com/
2. Create or select a project (e.g., `AMATYA`) and link a billing account (Google provides a monthly free tier credit).
3. Go to **APIs & Services → Library** and enable:
   - **Geocoding API**
   - **Places API (New)**
   - **Directions API** (or **Routes API**)
   - **Distance Matrix API**
4. Go to **APIs & Services → Credentials → + Create Credentials → API key**.
5. Restrict the key to only the enabled Maps APIs, then save it:
   ```bash
   python -c "from memory.config_manager import save_service_key; save_service_key('google_maps', 'YOUR_GOOGLE_MAPS_KEY')"
   ```

---

## 3. AI Trading (`alpha_vantage_api_key`, `finnhub_api_key`, `binance_api_key`)

`actions/ai_trading.py` works out of the box with free public quotes. Add these optional keys for higher rate limits and richer technical indicators:

- **Alpha Vantage (Free Tier):**
  1. Go to https://www.alphavantage.co/support/#api-key, enter your email, and copy the key.
  2. Save with `save_service_key('ai_trading_alphavantage', 'YOUR_KEY')`.
- **Finnhub (Free Tier):**
  1. Sign up at https://finnhub.io/register and copy your Dashboard API Key.
  2. Save with `save_service_key('ai_trading_finnhub', 'YOUR_KEY')`.
- **Binance (Optional, Read-Only):**
  1. Log in to https://www.binance.com → **Profile → API Management → Create API**.
  2. Enable **Read Info ONLY** (never enable Withdrawals unless explicitly intended).
  3. Save with `save_service_key('ai_trading_binance', 'YOUR_KEY')`.

---

## 4. Travel Booking (`amadeus_api_key`, `amadeus_api_secret`, `rapidapi_travel_key`)

`actions/travel_booking.py` generates live flight, train, bus, and hotel links without keys. For structured API pricing:

- **Amadeus for Developers (Free Test Tier):**
  1. Register at https://developers.amadeus.com/ → **My Self-Service Workspace → Create new app**.
  2. Copy **API Key** and **API Secret**:
     ```bash
     python -c "
     from memory.config_manager import save_service_key
     save_service_key('travel_amadeus_key', 'YOUR_AMADEUS_KEY')
     save_service_key('travel_amadeus_secret', 'YOUR_AMADEUS_SECRET')
     "
     ```
- **RapidAPI Travel (Optional):**
  1. Sign up at https://rapidapi.com/, subscribe to a free travel API, and copy `X-RapidAPI-Key`.
  2. Save with `save_service_key('travel_rapidapi', 'YOUR_RAPIDAPI_KEY')`.

---

## 5. WhatsApp Connector

### Option A — Local WhatsApp Web (Recommended — Zero API Keys)
AMATYA's `actions/whatsapp_connector.py` works directly with **WhatsApp Web**:
1. Open https://web.whatsapp.com in your browser and scan the QR code once with your phone.
2. No Meta Business account, no webhooks, no templates, and no billing required.

### Option B — Meta WhatsApp Cloud API (Optional, Enterprise/Headless)
1. Open https://developers.facebook.com/ → **Create App** → choose **Connect with customers through WhatsApp**.
2. Open the WhatsApp Quickstart / API Setup screen and copy:
   - **Phone Number ID** → `whatsapp_phone_id`
   - **Access Token** → `whatsapp_access_token` (use a System User token for permanent access)
   - **Verified Recipient Number** (E.164 format, e.g. `+91XXXXXXXXXX`) → `whatsapp_default_recipient`
3. Note: Meta requires a verified Business Portfolio & payment method on file for production outbound delivery.

---

## 6. AgentRing (VoIP Phone Calling) & Mobile Alerts

AMATYA supports four phone ringing backends (`actions/phone_ring.py`): **AgentRing**, **KDE Connect**, **ADB**, and **Ntfy**.

### AgentRing Setup (Hosted Relay — Easiest)
1. Sign in at **https://agentring.io** (passwordless email link).
2. Install the **AgentRing** Android app on your phone and scan the pairing QR code from your dashboard.
3. Copy your **Relay URL** (`https://agentring.io/t/tnt_...`) and **API Key** (`ak_...`) from the dashboard.
4. Initialize AgentRing on your workstation:
   ```bash
   agentring init --relay https://agentring.io/t/YOUR_TENANT_ID --api-key ak_YOUR_API_KEY
   agentring status
   ```
5. Test sending a message or placing a call:
   ```bash
   agentring msg "AMATYA connected!"
   agentring call
   ```
   *(Self-hosting option: you can also run your own relay with Docker from https://github.com/mutonby/agentring.)*

### KDE Connect & Ntfy (Zero-Relay Alternatives)
- **KDE Connect:** Install KDE Connect on your PC and phone, pair over Wi-Fi — AMATYA auto-discovers paired devices via `kdeconnect-cli`.
- **Ntfy.sh:** Install the free **ntfy** app on Android/iOS and subscribe to the `ntfy_topic` generated in `config/api_keys.json`.

---

## 7. Repomix, MarkItDown & Browser Use

- **Repomix (`pack_codebase`):** Requires Node.js / `npx` (`npx --yes repomix`) with an automatic pure-Python fallback if `npx` is unavailable. Automatically redacts secrets and excludes `config/api_keys.json` and `.env`.
- **MarkItDown (`convert_document_to_markdown`):** Installed via `pip install "markitdown[all]"`. Converts PDFs, DOCX, PPTX, XLSX/XLS, and CSV/HTML into clean Markdown.
- **Browser Use (`browser_use_agent`):** Installed via `pip install browser-use` (with Playwright Chromium). Uses your configured `gemini_api_key` automatically.

---

## 8. Environment Variables & Verification

Instead of `config/api_keys.json`, you may export any key in `~/.bashrc` or `~/.zshrc`:

```bash
export GEMINI_API_KEY="YOUR_GEMINI_KEY"
export GOOGLE_MAPS_API_KEY="YOUR_GOOGLE_MAPS_KEY"
export ALPHA_VANTAGE_API_KEY="YOUR_ALPHA_VANTAGE_KEY"
export FINNHUB_API_KEY="YOUR_FINNHUB_KEY"
export BINANCE_API_KEY="YOUR_BINANCE_KEY"
export AMADEUS_API_KEY="YOUR_AMADEUS_KEY"
export AMADEUS_API_SECRET="YOUR_AMADEUS_SECRET"
export RAPIDAPI_TRAVEL_KEY="YOUR_RAPIDAPI_KEY"
export WHATSAPP_PHONE_ID="YOUR_PHONE_ID"
export WHATSAPP_ACCESS_TOKEN="YOUR_WA_TOKEN"
export WHATSAPP_DEFAULT_RECIPIENT="+91XXXXXXXXXX"
export SPECIALIST_API_KEY="YOUR_SPECIALIST_KEY"
```

### Verify Configured Keys (Safe Boolean Check — Prints No Secrets)
```bash
python -c "from memory.config_manager import get_service_keys_status; print(get_service_keys_status())"
```
