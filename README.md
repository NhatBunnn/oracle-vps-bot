# Oracle Cloud Always Free VPS Sniper Bot

> **[English](#english)** | **[Tiếng Việt](#tiếng-việt)**

---

<a id="english"></a>
## English

An automated bot that periodically calls the Oracle Cloud Infrastructure (OCI) API to provision an **Always Free** VPS (e.g., `VM.Standard.A1.Flex` 2 OCPU / 12 GB RAM in Singapore `ap-singapore-1`) when capacity is frequently exhausted (`Out of host capacity`).

### 1. Install Dependencies

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### 2. Get an API Key from Oracle Cloud Console

1. Sign in to Oracle Cloud Console -> click **Profile** (top right) -> **My profile**.
2. Go to **API keys** -> **Add API key** -> select **Generate API key pair**.
3. Download the **Private Key** (`.pem`) and save it to `C:\Users\<YourUser>\.oci\oci_api_key.pem`.
4. Click **Add**, then copy the **Configuration file preview** and save it as `C:\Users\<YourUser>\.oci\config`.
5. Update `key_file=...` in `config` to point to the `.pem` file you downloaded.

### 3. Collect Required OCIDs for `.env`

Copy `.env.example` to `.env` and fill in the following values:

- **`COMPARTMENT_ID`**: Go to **Identity & Security -> Compartments** (or use your **Tenancy OCID** from `~/.oci/config`).
- **`SUBNET_ID`**: Go to **Networking -> Virtual Cloud Networks** -> select your VCN (or click **Start VCN Wizard -> Create VCN with Internet Connectivity**) -> open **Public Subnet** -> copy its **OCID**.
- **`IMAGE_ID`**:
  - Quickest way: Go to **Compute -> Instances -> Create instance**, pick your OS (e.g., **Ubuntu 24.04 Minimal aarch64** for `VM.Standard.A1.Flex`), click **Change image**, or look up the image OCID for your region (e.g., `ap-singapore-1`) at [Oracle Cloud Images](https://docs.oracle.com/en-us/iaas/images/).
  - Note: `VM.Standard.A1.Flex` uses the **ARM (`aarch64`)** architecture, so you must pick an `aarch64` image.
- **`SSH_PUBLIC_KEY`**: Run `ssh-keygen -t ed25519` in PowerShell (if you don't have one yet), then copy the contents of `C:\Users\<YourUser>\.ssh\id_ed25519.pub`.

### 4. Run with the GUI (Recommended)

Double-click `RUN.bat` on Windows to launch the GUI directly without keeping a CMD window open, or run:

```powershell
python gui.py
```

In the GUI you can:
- **Language & Theme (Sidebar)**: English is the default (`APP_LANG=en`); switch to **Tiếng Việt** (`vi`) or change Dark/Light/System theme anytime from the sidebar.
- **`OCI & Keys (.env)` tab**: Enter or paste **OCI Configuration file preview** + **Private Key (`.pem`)** to save `~/.oci/config`, fill in OCIDs / `SSH_PUBLIC_KEY`, and click **Save Config (.env)**.
- **`VPS & Notify` tab**: Configure Shape, OCPU, RAM, retry interval, and Telegram/Discord Token/Webhook (with a **Send Test Notification** button).
- **`Dashboard & Logs` tab**: Validate configuration, Start/Stop the bot anytime, and watch real-time logs.
- **`Run History` tab**: View total attempts, total runtime, and per-session history (`history.json`).

### 5. Validate Config & Run via CLI

```powershell
python bot.py --check
```

If you see `Valid Subnet`, `Valid Image`, and `Configuration is ready!`, your setup is ready.

Run the bot in CLI mode:

```powershell
python bot.py
# Optional: override language for logs/output
python bot.py --lang vi
```

- The bot retries creating the VPS every `90 - 105` seconds by default (configurable in `.env`).
- Avoid setting `RETRY_INTERVAL_SECONDS` too low (< 60s) to prevent Oracle rate limiting (`429 TooManyRequests`).
- Once created, the bot writes to `bot.log`, prints the Public IP (if available), and sends a Telegram/Discord notification (if configured).

---

<a id="tiếng-việt"></a>
## Tiếng Việt

Bot tự động gọi Oracle Cloud Infrastructure (OCI) API định kỳ để tạo VPS **Always Free** (ví dụ `VM.Standard.A1.Flex` 2 OCPU / 12 GB RAM tại Singapore `ap-singapore-1`) khi khu vực đó thường xuyên báo hết slot (`Out of host capacity`).

### 1. Cài đặt thư viện

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### 2. Lấy API Key từ Oracle Cloud Console

1. Đăng nhập Oracle Cloud Console -> bấm vào biểu tượng **Profile** (góc trên bên phải) -> **My profile**.
2. Chọn **API keys** -> **Add API key** -> chọn **Generate API key pair**.
3. Tải **Private Key** (`.pem`) về máy, lưu tại `C:\Users\<TenUser>\.oci\oci_api_key.pem`.
4. Bấm **Add**, sau đó copy đoạn **Configuration file preview** và lưu thành file `C:\Users\<TenUser>\.oci\config`.
5. Sửa dòng `key_file=...` trong file `config` trỏ đúng tới đường dẫn file `.pem` bạn vừa tải.

### 3. Lấy các OCID cần thiết để điền vào `.env`

Copy `.env.example` thành `.env` rồi điền các thông tin sau:

- **`COMPARTMENT_ID`**: Vào **Identity & Security -> Compartments** (hoặc dùng chính **Tenancy OCID** trong file `~/.oci/config`).
- **`SUBNET_ID`**: Vào **Networking -> Virtual Cloud Networks** -> chọn VCN (nếu chưa có thì bấm **Start VCN Wizard -> Create VCN with Internet Connectivity**) -> vào **Public Subnet** -> copy **OCID**.
- **`IMAGE_ID`**:
  - Cách nhanh nhất: Vào **Compute -> Instances -> Create instance**, chọn OS bạn muốn (ví dụ **Ubuntu 24.04 Minimal aarch64** cho `VM.Standard.A1.Flex`), bấm **Change image**, hoặc kiểm tra OCID image của region `ap-singapore-1` tại trang [Oracle Cloud Images](https://docs.oracle.com/en-us/iaas/images/).
  - Lưu ý: `VM.Standard.A1.Flex` dùng kiến trúc **ARM (`aarch64`)**, bắt buộc chọn Image có chữ `aarch64`.
- **`SSH_PUBLIC_KEY`**: Mở PowerShell chạy `ssh-keygen -t ed25519` (nếu chưa có), rồi copy toàn bộ nội dung file `C:\Users\<TenUser>\.ssh\id_ed25519.pub`.

### 4. Chạy bằng Giao diện (GUI) — Khuyên dùng

Trên Windows, bấm đúp vào file `RUN.bat` để mở thẳng giao diện GUI mà không hiện cửa sổ CMD, hoặc chạy:

```powershell
python gui.py
```

Trong giao diện GUI bạn có thể:
- **Ngôn ngữ & Giao diện (Thanh bên trái)**: Mặc định là **English** (`APP_LANG=en`), có thể chuyển sang **Tiếng Việt** (`vi`) hoặc đổi Dark/Light/System bất cứ lúc nào.
- **Tab `OCI & Keys (.env)`**: Nhập trực tiếp hoặc dán **OCI Configuration file preview** + **Private Key (`.pem`)** để lưu vào `~/.oci/config`, và điền các OCID / `SSH_PUBLIC_KEY` rồi bấm **Lưu cấu hình (`.env`)**.
- **Tab `Cấu hình VPS & Notify`**: Tùy chỉnh Shape, OCPU, RAM, thời gian thử lại, và Token/Webhook của Telegram/Discord (có nút **Gửi thử thông báo**).
- **Tab `Điều khiển & Log`**: Kiểm tra cấu hình, Bắt đầu / Dừng bot bất cứ lúc nào và theo dõi log trực tiếp theo thời gian thực.
- **Tab `Lịch sử chạy`**: Xem tổng số lần thử, tổng thời gian đã canh và chi tiết từng phiên chạy (`history.json`).

### 5. Kiểm tra cấu hình & Chạy bằng CLI

```powershell
python bot.py --check
```

Nếu thấy báo `Valid Subnet` / `Subnet hợp lệ`, `Valid Image` / `Image hợp lệ`, `Configuration is ready!` / `Cấu hình sẵn sàng!` là bạn đã điền đúng hết.

Chạy bot ở chế độ dòng lệnh:

```powershell
python bot.py
# Tùy chọn: chỉ định ngôn ngữ log/CLI
python bot.py --lang vi
```

- Bot sẽ tự động thử tạo VPS mỗi `90 - 105` giây (tùy chỉnh trong `.env`).
- Không nên đặt `RETRY_INTERVAL_SECONDS` quá thấp (< 60s) để tránh bị Oracle giới hạn tốc độ (`429 TooManyRequests`).
- Khi tạo thành công, bot sẽ ghi log vào `bot.log`, in ra Public IP (nếu có) và gửi thông báo qua Telegram/Discord (nếu bạn cấu hình).
