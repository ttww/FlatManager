# FlatManager User Documentation (Admin + Guest)

This guide explains the normal day-to-day workflow for both:

- Admin users (`http://localhost:7979`)
- Guest users (`http://localhost:8081`)

It is written as a step-by-step quick guide with screenshots.

## 1. Admin Guide

### 1.1 Login to Admin UI

1. Open `http://localhost:7979`.
2. Enter your admin token.
3. Click **Continue**.

![Admin Login](./screenshots/admin-01-login.png)

Notes:
- The token comes from your backend environment (`ADMIN_TOKEN` in `api/.env`).
- If login fails, verify API is running and token is correct.

### 1.2 Manage Apartments and Share Guest Links

The **Apartments** page is where you create apartments, assign timezones, and generate the guest-facing QR code / deep-link for each apartment.

#### Generate a Guest QR Code

1. Open **Apartments** in the left menu.
2. Find the apartment row you want to share.
3. Click **QR Code**.
4. A modal opens showing:
   - A scannable QR code that opens the guest UI pre-filled with the apartment ID.
   - The full guest link as text.
   - **Copy Link** — copies the URL to the clipboard.
   - **Download PNG** — saves a high-resolution QR image for printing or embedding in welcome materials.

![Admin QR Code Modal](./screenshots/admin-07-qr-modal.png)

> Guests who scan the code go directly to the door-open form with the apartment ID already filled in — they only need to enter their access code.

---

### 1.3 Create an Access Code

1. Open **Access Codes** in the left menu.
2. Fill in:
   - Apartment ID
   - Numeric Code
   - Valid From / Valid Until
   - Optional booking reference and guest name
3. Click **Create Code**.
4. Confirm the new row appears in the code table.

Newly created codes are shown in the table only until the page is reloaded. Existing codes cannot be recovered because only one-way hashes are stored. Use **Edit** to change the validity window, use limit, booking reference, or guest name.

![Admin Access Codes](./screenshots/admin-02-codes.png)

Tips:
- Use a future **Valid Until** time.
- The status reflects whether the code is currently usable, including its validity window and remaining uses.
- If guest access is denied, check the code's status and validity range.

### 1.4 Manage Devices

1. Open **Devices**.
2. Confirm at least one device exists for the apartment.
3. Check status is **online**.
4. Check **Last reported Wi-Fi** for the SSID reported with the firmware version.
   This may be outdated when the device is offline, and older firmware reports no SSID.
5. Use **Rotate Token** only when re-provisioning a device.

![Admin Devices](./screenshots/admin-03-devices.png)

Why this matters:
- Guest access can only trigger a door command when a device is registered for the apartment.

### 1.5 Check Command History

1. Open **Commands**.
2. Look for rows with status changes (`pending` -> `delivered` -> `done`).
3. Use this page to confirm whether an open request reached the device.

![Admin Commands](./screenshots/admin-04-commands.png)

### 1.6 Check Access Logs

1. Open **Access Logs**.
2. Use this page to audit each attempt:
   - `success`
   - `denied`
   - reason text (for example `accepted`, `validation_failed`)

![Admin Access Logs](./screenshots/admin-05-logs.png)

### 1.7 Trigger Manual Open (Support)

1. Open **Support**.
2. Enter apartment ID.
3. Click **Trigger Manual Open**.
4. Verify result in **Commands** and **Access Logs**.

![Admin Support](./screenshots/admin-06-support.png)

Use this only for verified support cases.

---

## 2. Guest Guide

### 2.1 Receiving Your Guest Link

Your host provides access as a **QR code** or a direct link — you do not need to know the apartment ID yourself.

![Guest QR Code](./screenshots/guest-00-qr.png)

**To use the QR code:**
1. Open your phone's camera (or a QR scanner app).
2. Point it at the printed or on-screen QR code.
3. Tap the notification that appears — your browser opens directly to the door-open form with the apartment ID already filled in.

**If you received a link instead:**
- Tap or click the link. It opens the same form with the apartment ID pre-filled.
- You can bookmark it for the duration of your stay.

> The link looks like `https://<host>/guest/?apartment_id=<your-apartment>`. You only need to enter your access code — everything else is handled automatically.

---

### 2.2 Open Door Request (Normal Flow)

1. Open `http://localhost:8081`.
2. Enter apartment ID (pre-filled when arriving via QR code or link).
3. Enter access code.
4. Click **Open Door**.

![Guest Open Form](./screenshots/guest-01-open-form.png)

### 2.3 Successful Request

If the request is valid, the user sees a success message (language depends on selected locale).

![Guest Success](./screenshots/guest-02-success.png)

### 2.4 Failed Request

If code is wrong/expired/inactive, the user sees a denial message.

![Guest Denied](./screenshots/guest-03-denied.png)

---

## 2.5 Multilingual Interface (22 Languages)

FlatManager supports **22 languages** with full interface localization. Guests can select their preferred language from the dropdown at the top of the page.

<h4>🇬🇧 English & Western European</h4>
<p>
   <strong>English</strong><br>
   <img src="./screenshots/guest-en.png" alt="Guest UI in English" width="420">
</p>
<p>
   <strong>German</strong><br>
   <img src="./screenshots/guest-de.png" alt="Guest UI in German" width="420">
</p>
<p>
   <strong>French</strong><br>
   <img src="./screenshots/guest-fr.png" alt="Guest UI in French" width="420">
</p>
<p>
   <strong>Spanish</strong><br>
   <img src="./screenshots/guest-es.png" alt="Guest UI in Spanish" width="420">
</p>
<p>
   <strong>Portuguese</strong><br>
   <img src="./screenshots/guest-pt.png" alt="Guest UI in Portuguese" width="420">
</p>
<p>
   <strong>Esperanto</strong><br>
   <img src="./screenshots/guest-eo.png" alt="Guest UI in Esperanto" width="420">
</p>
<p>
   <strong>Klingon</strong><br>
   <img src="./screenshots/guest-kli.png" alt="Guest UI in Klingon" width="420">
</p>
<p>
   <strong>High Valyrian</strong><br>
   <img src="./screenshots/guest-hvl.png" alt="Guest UI in High Valyrian" width="420">
</p>
<p>
   <strong>Na'vi</strong><br>
   <img src="./screenshots/guest-nav.png" alt="Guest UI in Na'vi" width="420">
</p>
<p>
   <strong>Latin</strong><br>
   <img src="./screenshots/guest-la.png" alt="Guest UI in Latin" width="420">
</p>

<h4>🇪🇺 Eastern European & Mediterranean</h4>
<p>
   <strong>Czech</strong><br>
   <img src="./screenshots/guest-cs.png" alt="Guest UI in Czech" width="420">
</p>
<p>
   <strong>Polish</strong><br>
   <img src="./screenshots/guest-pl.png" alt="Guest UI in Polish" width="420">
</p>
<p>
   <strong>Hungarian</strong><br>
   <img src="./screenshots/guest-hu.png" alt="Guest UI in Hungarian" width="420">
</p>
<p>
   <strong>Ukrainian</strong><br>
   <img src="./screenshots/guest-uk.png" alt="Guest UI in Ukrainian" width="420">
</p>
<p>
   <strong>Russian</strong><br>
   <img src="./screenshots/guest-ru.png" alt="Guest UI in Russian" width="420">
</p>
<p>
   <strong>Greek</strong><br>
   <img src="./screenshots/guest-el.png" alt="Guest UI in Greek" width="420">
</p>

<h4>🌏 Asian Languages</h4>
<p>
   <strong>Japanese</strong><br>
   <img src="./screenshots/guest-ja.png" alt="Guest UI in Japanese" width="420">
</p>
<p>
   <strong>Chinese</strong><br>
   <img src="./screenshots/guest-zh.png" alt="Guest UI in Chinese" width="420">
</p>
<p>
   <strong>Korean</strong><br>
   <img src="./screenshots/guest-ko.png" alt="Guest UI in Korean" width="420">
</p>
<p>
   <strong>Hindi</strong><br>
   <img src="./screenshots/guest-hi.png" alt="Guest UI in Hindi" width="420">
</p>

<h4>🌍 Middle East</h4>
<p>
   <strong>Arabic</strong><br>
   <img src="./screenshots/guest-ar.png" alt="Guest UI in Arabic" width="420">
</p>
<p>
   <strong>Hebrew</strong><br>
   <img src="./screenshots/guest-he.png" alt="Guest UI in Hebrew" width="420">
</p>

---

## 3. Quick Troubleshooting Checklist

If guests cannot open the door:

1. In Admin **Access Codes**, verify code exists, is active, and valid now.
2. In Admin **Devices**, verify apartment has a registered online device.
3. In Admin **Commands**, verify command is created and reaches `done`.
4. In Admin **Access Logs**, inspect `result` and `reason`.
5. Use **Support -> Trigger Manual Open** for fallback.

---

## 4. Hardware & Device Documentation

FlatManager includes complete hardware documentation and 3D-printable models for building your own door opener device.

### Circuit Diagram

**ESP32 Relay Configuration:**

<p align="center">
  <img src="./images/circuit_esp32.png" width="500" alt="ESP32 relay wiring diagram for door opener">
</p>

### Images

The `docs/images/` folder contains:
- **circuit_esp32.png** — Wiring diagram for ESP32 relay configuration
- **opener_device_inside.jpg** — Internal view of a built and assembled device
- **opener_device_outside.jpg** — External view of a completed 3D-printed enclosure

### 3D Models

The `docs/models/` folder contains the door opener housing in two formats:
- **DoorOpener v3.stl** — Standard STL format for 3D printing
- **DoorOpener v3.3mf** — 3MF format with material and color information

Both files represent the same v3 design suitable for compact mounting on standard door frames.

---

## 5. URL Overview

- Admin UI: `http://localhost:7979`
- Guest UI: `http://localhost:8081`
- API base: `http://localhost:8000`


## Wi-Fi Watcher

Open **Admin > Wi-Fi Watcher** to inspect reports from devices running the
`wifi-watcher` application. Select a controller, choose the latest scan or a
historical snapshot, and search for an IP, DNS name, or MAC address. The view
refreshes automatically and retains access to the latest 100 reports per controller.

Each snapshot shows its Wi-Fi network, gateway, receipt time, probe count,
duration, and completion state. Ping replies and newly observed ARP entries are
fresh evidence. Cache-only entries do not prove that a device is still present.
MACs and DNS names may be unknown. Multiple addresses can belong to one physical
device. Last-confirmed values use server report times within the same network;
they do not establish device identity when no MAC is available.

Partial or old snapshots are marked explicitly. Missing-device alerts are not
active yet. Local test scans are not a watchlist for the later Luna installation.
