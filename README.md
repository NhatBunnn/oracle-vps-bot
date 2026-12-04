# Oracle Cloud Always Free VPS Sniper Bot

Bot tự động gọi Oracle Cloud Infrastructure (OCI) API định kỳ để tạo VPS **Always Free** (ví dụ `VM.Standard.A1.Flex` 2 OCPU / 12 GB RAM tại Singapore `ap-singapore-1`) khi khu vực đó thường xuyên báo hết slot (`Out of host capacity`).

## 1. Cài đặt thư viện

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

## 2. Lấy API Key từ Oracle Cloud Console

1. Đăng nhập Oracle Cloud Console -> bấm vào biểu tượng **Profile** (góc trên bên phải) -> **My profile**.
2. Chọn **API keys** -> **Add API key** -> chọn **Generate API key pair**.
3. Tải **Private Key** (`.pem`) về máy, lưu tại `C:\Users\<TenUser>\.oci\oci_api_key.pem`.
4. Bấm **Add**, sau đó copy đoạn **Configuration file preview** và lưu thành file `C:\Users\<TenUser>\.oci\config`.
5. Sửa dòng `key_file=...` trong file `config` trỏ đúng tới đường dẫn file `.pem` bạn vừa tải.

## 3. Lấy các OCID cần thiết để điền vào `.env`

Copy `.env.example` thành `.env` rồi điền các thông tin sau:

- **`COMPARTMENT_ID`**: Vào **Identity & Security -> Compartments** (hoặc dùng chính **Tenancy OCID** trong file `~/.oci/config`).
- **`SUBNET_ID`**: Vào **Networking -> Virtual Cloud Networks** -> chọn VCN (nếu chưa có thì bấm **Start VCN Wizard -> Create VCN with Internet Connectivity**) -> vào **Public Subnet** -> copy **OCID**.
- **`IMAGE_ID`**:
  - Cách nhanh nhất: Vào **Compute -> Instances -> Create instance**, chọn OS bạn muốn (ví dụ **Ubuntu 24.04 Minimal aarch64** cho `VM.Standard.A1.Flex`), bấm **Change image**, hoặc kiểm tra OCID image của region `ap-singapore-1` tại trang [Oracle Cloud Images](https://docs.oracle.com/en-us/iaas/images/).
  - Lưu ý: `VM.Standard.A1.Flex` dùng kiến trúc **ARM (`aarch64`)**, bắt buộc chọn Image có chữ `aarch64`.
- **`SSH_PUBLIC_KEY`**: Mở PowerShell chạy `ssh-keygen -t ed25519` (nếu chưa có), rồi copy toàn bộ nội dung file `C:\Users\<TenUser>\.ssh\id_ed25519.pub`.

## 4. Chạy bằng Giao diện (GUI) — Khuyên dùng

```powershell
python gui.py
```

Hoặc trên Windows, bấm đúp vào file `RUN.bat`.

Trong giao diện GUI bạn có thể:
- **Tab `OCI & Keys (.env)`**: Nhập trực tiếp hoặc dán **OCI Configuration file preview** + **Private Key (`.pem`)** để lưu vào `~/.oci/config`, và điền các OCID / `SSH_PUBLIC_KEY` rồi bấm **Lưu cấu hình (`.env`)**.
- **Tab `Cấu hình VPS & Notify`**: Tùy chỉnh Shape, OCPU, RAM, thời gian thử lại, và Token/Webhook của Telegram/Discord (có nút **Gửi thử thông báo**).
- **Tab `Điều khiển & Log`**: Kiểm tra cấu hình, Bắt đầu / Dừng bot bất cứ lúc nào và theo dõi log trực tiếp theo thời gian thực.
- **Tab `Lịch sử chạy`**: Xem tổng số lần thử, tổng thời gian đã canh và chi tiết từng phiên chạy (`history.json`).

## 5. Kiểm tra cấu hình & Chạy bằng CLI

```powershell
python bot.py --check
```

Nếu thấy báo `Subnet hợp lệ`, `Image hợp lệ`, `Cấu hình sẵn sàng!` là bạn đã điền đúng hết.

Chạy bot ở chế độ dòng lệnh:

```powershell
python bot.py
```

- Bot sẽ tự động thử tạo VPS mỗi `90 - 105` giây (tùy chỉnh trong `.env`).
- Không nên đặt `RETRY_INTERVAL_SECONDS` quá thấp (< 60s) để tránh bị Oracle giới hạn tốc độ (`429 TooManyRequests`).
- Khi tạo thành công, bot sẽ ghi log vào `bot.log`, in ra Public IP (nếu có) và gửi thông báo qua Telegram/Discord (nếu bạn cấu hình).
