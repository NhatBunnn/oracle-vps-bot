import configparser
import logging
import os
import queue
import re
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox
from typing import Dict, Optional

import customtkinter as ctk
import oci
from dotenv import dotenv_values, set_key

import bot

APP_TITLE = "Oracle Cloud VPS Sniper"
APP_SUBTITLE = "Always Free Auto-Provisioner"
BASE_DIR = Path(__file__).resolve().parent
ENV_PATH = BASE_DIR / ".env"
ENV_EXAMPLE_PATH = BASE_DIR / ".env.example"

ENV_DEFAULTS: Dict[str, str] = {
    "OCI_CONFIG_FILE": "~/.oci/config",
    "OCI_PROFILE": "DEFAULT",
    "COMPARTMENT_ID": "",
    "AVAILABILITY_DOMAIN": "AUTO",
    "SUBNET_ID": "",
    "IMAGE_ID": "",
    "SSH_PUBLIC_KEY": "",
    "DISPLAY_NAME": "free-vps-singapore",
    "SHAPE": "VM.Standard.A1.Flex",
    "OCPUS": "2",
    "MEMORY_IN_GBS": "12",
    "BOOT_VOLUME_SIZE_IN_GBS": "50",
    "RETRY_INTERVAL_SECONDS": "90",
    "RETRY_JITTER_SECONDS": "15",
    "TELEGRAM_BOT_TOKEN": "",
    "TELEGRAM_CHAT_ID": "",
    "DISCORD_WEBHOOK_URL": "",
}


class QueueLogHandler(logging.Handler):
    """Logging handler that forwards log records to a thread-safe queue."""

    def __init__(self, log_queue: queue.Queue) -> None:
        super().__init__()
        self.log_queue = log_queue
        self.setFormatter(
            logging.Formatter("%(asctime)s [%(levelname)s] %(message)s", "%H:%M:%S")
        )

    def emit(self, record: logging.LogRecord) -> None:
        try:
            msg = self.format(record)
            self.log_queue.put((record.levelname, msg))
        except Exception:
            pass


def read_env_dict() -> Dict[str, str]:
    """Load current .env values merged with defaults."""
    merged = dict(ENV_DEFAULTS)
    source = ENV_PATH if ENV_PATH.exists() else ENV_EXAMPLE_PATH
    if source.exists():
        raw = dotenv_values(source)
        for key, val in raw.items():
            if key in merged and val is not None:
                merged[key] = val
    return merged


def write_env_dict(values: Dict[str, str]) -> None:
    """Persist key-value pairs to .env, seeding from .env.example if needed."""
    if not ENV_PATH.exists():
        if ENV_EXAMPLE_PATH.exists():
            ENV_PATH.write_text(
                ENV_EXAMPLE_PATH.read_text(encoding="utf-8"), encoding="utf-8"
            )
        else:
            ENV_PATH.write_text("", encoding="utf-8")

    for key, val in values.items():
        set_key(str(ENV_PATH), key, val.strip(), quote_mode="auto")


class OracleBotApp(ctk.CTk):
    """Modern CustomTkinter GUI for Oracle Cloud Always Free VPS Sniper."""

    def __init__(self) -> None:
        super().__init__()
        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")

        self.title(f"{APP_TITLE} — Open Source Edition")
        self.geometry("1120x740")
        self.minsize(960, 640)

        self.log_queue: queue.Queue = queue.Queue()
        self.status_queue: queue.Queue = queue.Queue()
        self.stop_event = threading.Event()
        self.worker_thread: Optional[threading.Thread] = None
        self.countdown_remaining = 0

        self.env_vars: Dict[str, tk.StringVar] = {}
        self.oci_vars: Dict[str, tk.StringVar] = {}
        self._secret_entries: list[tuple[ctk.CTkEntry, ctk.CTkButton]] = []

        self._init_variables()
        self._build_layout()
        self._attach_logger()
        self._load_env_into_ui()
        self._load_oci_config_into_ui(silent=True)
        self._refresh_history_ui()

        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(100, self._poll_queues)
        self.after(1000, self._tick_countdown)

    def _init_variables(self) -> None:
        for key, default in ENV_DEFAULTS.items():
            self.env_vars[key] = tk.StringVar(value=default)

        for key in ("user", "fingerprint", "tenancy", "region", "key_file"):
            self.oci_vars[key] = tk.StringVar(value="")

    def _attach_logger(self) -> None:
        handler = QueueLogHandler(self.log_queue)
        bot.logger.addHandler(handler)

    def _build_layout(self) -> None:
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)

        # Sidebar
        self.sidebar = ctk.CTkFrame(self, width=230, corner_radius=0)
        self.sidebar.grid(row=0, column=0, sticky="nsew")
        self.sidebar.grid_rowconfigure(6, weight=1)

        brand_frame = ctk.CTkFrame(self.sidebar, fg_color="transparent")
        brand_frame.grid(row=0, column=0, padx=20, pady=(24, 18), sticky="ew")

        ctk.CTkLabel(
            brand_frame,
            text="ORACLE BOT",
            font=ctk.CTkFont(size=20, weight="bold"),
            text_color=("#C74634", "#F87171"),
        ).pack(anchor="w")
        ctk.CTkLabel(
            brand_frame,
            text=APP_SUBTITLE,
            font=ctk.CTkFont(size=12),
            text_color=("gray40", "gray65"),
        ).pack(anchor="w", pady=(2, 0))

        self.nav_buttons: Dict[str, ctk.CTkButton] = {}
        nav_items = [
            ("dashboard", "⚡  Điều khiển & Log"),
            ("keys", "🔑  OCI & Keys (.env)"),
            ("vps", "⚙  Cấu hình VPS & Notify"),
            ("history", "📊  Lịch sử chạy"),
        ]
        for idx, (key, label) in enumerate(nav_items, start=1):
            btn = ctk.CTkButton(
                self.sidebar,
                text=label,
                anchor="w",
                height=40,
                corner_radius=8,
                font=ctk.CTkFont(size=13, weight="bold"),
                command=lambda k=key: self._select_tab(k),
            )
            btn.grid(row=idx, column=0, padx=14, pady=4, sticky="ew")
            self.nav_buttons[key] = btn

        # Sidebar bottom status + theme
        bottom_box = ctk.CTkFrame(self.sidebar, fg_color="transparent")
        bottom_box.grid(row=7, column=0, padx=16, pady=(8, 20), sticky="ew")

        self.sidebar_status_pill = ctk.CTkLabel(
            bottom_box,
            text="● Sẵn sàng",
            font=ctk.CTkFont(size=12, weight="bold"),
            text_color=("#15803D", "#4ADE80"),
        )
        self.sidebar_status_pill.pack(anchor="w", pady=(0, 10))

        ctk.CTkLabel(
            bottom_box,
            text="Giao diện",
            font=ctk.CTkFont(size=11),
            text_color=("gray40", "gray60"),
        ).pack(anchor="w")
        self.theme_menu = ctk.CTkOptionMenu(
            bottom_box,
            values=["Dark", "Light", "System"],
            command=lambda m: ctk.set_appearance_mode(m.lower()),
            height=30,
        )
        self.theme_menu.set("Dark")
        self.theme_menu.pack(fill="x", pady=(4, 0))

        # Main container
        self.main_area = ctk.CTkFrame(self, corner_radius=0, fg_color="transparent")
        self.main_area.grid(row=0, column=1, sticky="nsew", padx=20, pady=18)
        self.main_area.grid_columnconfigure(0, weight=1)
        self.main_area.grid_rowconfigure(0, weight=1)

        self.frames: Dict[str, ctk.CTkFrame] = {}
        self._build_dashboard_tab()
        self._build_keys_tab()
        self._build_vps_tab()
        self._build_history_tab()
        self._select_tab("dashboard")

    def _select_tab(self, tab_key: str) -> None:
        for key, frame in self.frames.items():
            if key == tab_key:
                frame.grid(row=0, column=0, sticky="nsew")
            else:
                frame.grid_forget()

        for key, btn in self.nav_buttons.items():
            if key == tab_key:
                btn.configure(
                    fg_color=("#2563EB", "#1D4ED8"),
                    hover_color=("#1D4ED8", "#1E40AF"),
                    text_color="white",
                )
            else:
                btn.configure(
                    fg_color="transparent",
                    hover_color=("gray85", "gray22"),
                    text_color=("gray15", "gray85"),
                )

    # ------------------------------------------------------------------
    # Tab 1: Dashboard & Live Logs
    # ------------------------------------------------------------------
    def _build_dashboard_tab(self) -> None:
        frame = ctk.CTkFrame(self.main_area, fg_color="transparent")
        frame.grid_columnconfigure(0, weight=1)
        frame.grid_rowconfigure(2, weight=1)
        self.frames["dashboard"] = frame

        # Top stat cards
        cards_row = ctk.CTkFrame(frame, fg_color="transparent")
        cards_row.grid(row=0, column=0, sticky="ew", pady=(0, 14))
        cards_row.grid_columnconfigure((0, 1, 2), weight=1, uniform="stat")

        self.card_status = self._make_stat_card(
            cards_row, 0, "TRẠNG THÁI", "Sẵn sàng", "Nhấn Bắt đầu để canh VPS"
        )
        self.card_attempts = self._make_stat_card(
            cards_row, 1, "SỐ LẦN THỬ", "0", "Chưa chạy"
        )
        self.card_spec = self._make_stat_card(
            cards_row, 2, "CẤU HÌNH MỤC TIÊU", "VM.Standard.A1.Flex", "2 OCPU / 12 GB / 50 GB Boot"
        )

        # Action bar
        actions = ctk.CTkFrame(frame, corner_radius=10)
        actions.grid(row=1, column=0, sticky="ew", pady=(0, 14))

        self.btn_toggle = ctk.CTkButton(
            actions,
            text="▶  Bắt đầu canh VPS",
            height=40,
            width=190,
            font=ctk.CTkFont(size=14, weight="bold"),
            fg_color=("#16A34A", "#15803D"),
            hover_color=("#15803D", "#166534"),
            command=self._toggle_bot,
        )
        self.btn_toggle.pack(side="left", padx=(14, 10), pady=12)

        self.btn_check = ctk.CTkButton(
            actions,
            text="✓  Kiểm tra cấu hình",
            height=40,
            width=170,
            font=ctk.CTkFont(size=13, weight="bold"),
            fg_color=("#2563EB", "#1D4ED8"),
            hover_color=("#1D4ED8", "#1E40AF"),
            command=self._run_check_async,
        )
        self.btn_check.pack(side="left", padx=6, pady=12)

        self.auto_scroll_var = tk.BooleanVar(value=True)
        ctk.CTkCheckBox(
            actions,
            text="Tự cuộn log",
            variable=self.auto_scroll_var,
            font=ctk.CTkFont(size=12),
        ).pack(side="right", padx=(6, 14), pady=12)

        ctk.CTkButton(
            actions,
            text="Xóa log",
            height=34,
            width=90,
            fg_color=("gray75", "gray28"),
            hover_color=("gray65", "gray36"),
            text_color=("gray10", "gray90"),
            command=self._clear_log,
        ).pack(side="right", padx=6, pady=12)

        # Log console
        log_box = ctk.CTkFrame(frame, corner_radius=10)
        log_box.grid(row=2, column=0, sticky="nsew")
        log_box.grid_columnconfigure(0, weight=1)
        log_box.grid_rowconfigure(1, weight=1)

        ctk.CTkLabel(
            log_box,
            text="Nhật ký hoạt động (Live Console)",
            font=ctk.CTkFont(size=13, weight="bold"),
        ).grid(row=0, column=0, padx=14, pady=(10, 4), sticky="w")

        self.log_text = ctk.CTkTextbox(
            log_box,
            font=ctk.CTkFont(family="Consolas", size=12),
            wrap="word",
            state="disabled",
            corner_radius=8,
        )
        self.log_text.grid(row=1, column=0, padx=12, pady=(0, 12), sticky="nsew")
        self.log_text.tag_config("INFO", foreground="#CBD5E1")
        self.log_text.tag_config("WARNING", foreground="#FBBF24")
        self.log_text.tag_config("ERROR", foreground="#F87171")
        self.log_text.tag_config("SUCCESS", foreground="#4ADE80")

    def _make_stat_card(
        self, parent: ctk.CTkFrame, col: int, title: str, value: str, sub: str
    ) -> tuple[ctk.CTkLabel, ctk.CTkLabel]:
        card = ctk.CTkFrame(parent, corner_radius=10)
        pad_l = 0 if col == 0 else 6
        pad_r = 0 if col == 2 else 6
        card.grid(row=0, column=col, sticky="ew", padx=(pad_l, pad_r))

        ctk.CTkLabel(
            card,
            text=title,
            font=ctk.CTkFont(size=11, weight="bold"),
            text_color=("gray45", "gray60"),
        ).pack(anchor="w", padx=14, pady=(12, 2))

        val_lbl = ctk.CTkLabel(
            card,
            text=value,
            font=ctk.CTkFont(size=18, weight="bold"),
        )
        val_lbl.pack(anchor="w", padx=14)

        sub_lbl = ctk.CTkLabel(
            card,
            text=sub,
            font=ctk.CTkFont(size=12),
            text_color=("gray40", "gray65"),
        )
        sub_lbl.pack(anchor="w", padx=14, pady=(2, 12))
        return val_lbl, sub_lbl

    # ------------------------------------------------------------------
    # Tab 2: OCI & Keys (.env + ~/.oci/config + .pem)
    # ------------------------------------------------------------------
    def _build_keys_tab(self) -> None:
        frame = ctk.CTkFrame(self.main_area, fg_color="transparent")
        frame.grid_columnconfigure(0, weight=1)
        frame.grid_rowconfigure(0, weight=1)
        self.frames["keys"] = frame

        scroll = ctk.CTkScrollableFrame(frame, corner_radius=10)
        scroll.grid(row=0, column=0, sticky="nsew")
        scroll.grid_columnconfigure(0, weight=1)

        # --- Section 1: OCI API Key & Config ---
        sec1 = ctk.CTkFrame(scroll, corner_radius=10)
        sec1.grid(row=0, column=0, sticky="ew", padx=6, pady=(6, 12))
        sec1.grid_columnconfigure(1, weight=1)

        hdr1 = ctk.CTkFrame(sec1, fg_color="transparent")
        hdr1.grid(row=0, column=0, columnspan=3, sticky="ew", padx=14, pady=(12, 6))
        ctk.CTkLabel(
            hdr1,
            text="1. Oracle Cloud API Key & Config (~/.oci/config)",
            font=ctk.CTkFont(size=15, weight="bold"),
        ).pack(side="left")

        ctk.CTkButton(
            hdr1,
            text="Nạp từ file config",
            height=28,
            width=130,
            command=lambda: self._load_oci_config_into_ui(silent=False),
        ).pack(side="right", padx=(6, 0))
        ctk.CTkButton(
            hdr1,
            text="Dán Config Preview",
            height=28,
            width=145,
            fg_color=("#475569", "#334155"),
            hover_color=("#334155", "#1E293B"),
            command=self._open_paste_config_dialog,
        ).pack(side="right")

        self._add_form_row(
            sec1,
            1,
            "Đường dẫn OCI Config",
            self.env_vars["OCI_CONFIG_FILE"],
            browse_cmd=self._browse_oci_config,
        )
        self._add_form_row(sec1, 2, "OCI Profile", self.env_vars["OCI_PROFILE"])
        self._add_form_row(
            sec1,
            3,
            "User OCID",
            self.oci_vars["user"],
            placeholder="ocid1.user.oc1..aaaa...",
        )
        self._add_form_row(
            sec1,
            4,
            "Fingerprint",
            self.oci_vars["fingerprint"],
            placeholder="aa:bb:cc:dd:...",
        )
        self._add_form_row(
            sec1,
            5,
            "Tenancy OCID",
            self.oci_vars["tenancy"],
            placeholder="ocid1.tenancy.oc1..aaaa...",
        )
        self._add_form_row(
            sec1,
            6,
            "Region",
            self.oci_vars["region"],
            placeholder="ap-singapore-1",
        )
        self._add_form_row(
            sec1,
            7,
            "File Private Key (.pem)",
            self.oci_vars["key_file"],
            placeholder="~/.oci/oci_api_key.pem",
            browse_cmd=self._browse_pem_file,
        )

        ctk.CTkLabel(
            sec1,
            text="Dán Private Key (.pem) nếu muốn tạo/ghi file mới (tùy chọn):",
            font=ctk.CTkFont(size=12),
            text_color=("gray35", "gray70"),
        ).grid(row=8, column=0, columnspan=3, padx=14, pady=(8, 4), sticky="w")

        self.pem_textbox = ctk.CTkTextbox(
            sec1,
            height=86,
            font=ctk.CTkFont(family="Consolas", size=11),
            corner_radius=8,
        )
        self.pem_textbox.grid(row=9, column=0, columnspan=3, padx=14, pady=(0, 10), sticky="ew")

        ctk.CTkButton(
            sec1,
            text="💾  Lưu ~/.oci/config & Private Key",
            height=36,
            fg_color=("#0284C7", "#0369A1"),
            hover_color=("#0369A1", "#075985"),
            font=ctk.CTkFont(size=13, weight="bold"),
            command=self._save_oci_config_and_key,
        ).grid(row=10, column=0, columnspan=3, padx=14, pady=(0, 14), sticky="e")

        # --- Section 2: OCIDs & SSH Key (.env) ---
        sec2 = ctk.CTkFrame(scroll, corner_radius=10)
        sec2.grid(row=1, column=0, sticky="ew", padx=6, pady=(0, 10))
        sec2.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(
            sec2,
            text="2. Thông số tài nguyên & SSH Key (.env)",
            font=ctk.CTkFont(size=15, weight="bold"),
        ).grid(row=0, column=0, columnspan=3, padx=14, pady=(12, 8), sticky="w")

        self._add_form_row(
            sec2,
            1,
            "COMPARTMENT_ID",
            self.env_vars["COMPARTMENT_ID"],
            placeholder="ocid1.tenancy.oc1..aaaa... (hoặc compartment OCID)",
        )
        self._add_form_row(
            sec2,
            2,
            "SUBNET_ID",
            self.env_vars["SUBNET_ID"],
            placeholder="ocid1.subnet.oc1.ap-singapore-1.aaaa...",
        )
        self._add_form_row(
            sec2,
            3,
            "IMAGE_ID",
            self.env_vars["IMAGE_ID"],
            placeholder="ocid1.image.oc1.ap-singapore-1.aaaa...",
        )
        self._add_form_row(
            sec2,
            4,
            "AVAILABILITY_DOMAIN",
            self.env_vars["AVAILABILITY_DOMAIN"],
            placeholder="AUTO (hoặc UocY:AP-SINGAPORE-1-AD-1)",
        )
        self._add_form_row(
            sec2,
            5,
            "SSH_PUBLIC_KEY",
            self.env_vars["SSH_PUBLIC_KEY"],
            placeholder="ssh-ed25519 AAAA... user@pc",
            browse_cmd=self._browse_ssh_pub,
            is_secret=True,
        )

        # Bottom save bar
        save_bar = ctk.CTkFrame(frame, fg_color="transparent")
        save_bar.grid(row=1, column=0, sticky="ew", pady=(10, 0))
        self.keys_save_status = ctk.CTkLabel(
            save_bar, text="", font=ctk.CTkFont(size=12, weight="bold")
        )
        self.keys_save_status.pack(side="left", padx=6)

        ctk.CTkButton(
            save_bar,
            text="💾  Lưu cấu hình (.env)",
            height=40,
            width=200,
            font=ctk.CTkFont(size=14, weight="bold"),
            fg_color=("#16A34A", "#15803D"),
            hover_color=("#15803D", "#166534"),
            command=self._save_env_from_ui,
        ).pack(side="right")

    # ------------------------------------------------------------------
    # Tab 4: Run History
    # ------------------------------------------------------------------
    def _build_history_tab(self) -> None:
        frame = ctk.CTkFrame(self.main_area, fg_color="transparent")
        frame.grid_columnconfigure(0, weight=1)
        frame.grid_rowconfigure(2, weight=1)
        self.frames["history"] = frame

        cards_row = ctk.CTkFrame(frame, fg_color="transparent")
        cards_row.grid(row=0, column=0, sticky="ew", pady=(0, 14))
        cards_row.grid_columnconfigure((0, 1, 2), weight=1, uniform="hstat")

        self.hist_total_attempts = self._make_stat_card(
            cards_row, 0, "TỔNG SỐ LẦN THỬ", "0", "Tích lũy tất cả phiên"
        )
        self.hist_total_time = self._make_stat_card(
            cards_row, 1, "TỔNG THỜI GIAN CANH", "0s", "Tổng thời gian đã chạy"
        )
        self.hist_last_time = self._make_stat_card(
            cards_row, 2, "LẦN THỬ GẦN NHẤT", "Chưa có", "Lưu tự động tại history.json"
        )

        actions = ctk.CTkFrame(frame, corner_radius=10)
        actions.grid(row=1, column=0, sticky="ew", pady=(0, 14))

        ctk.CTkLabel(
            actions,
            text="Lịch sử các phiên chạy gần đây (tối đa 100 phiên)",
            font=ctk.CTkFont(size=13, weight="bold"),
        ).pack(side="left", padx=14, pady=12)

        ctk.CTkButton(
            actions,
            text="🗑  Xóa lịch sử",
            height=34,
            width=120,
            fg_color=("#DC2626", "#B91C1C"),
            hover_color=("#B91C1C", "#991B1B"),
            command=self._clear_history_confirm,
        ).pack(side="right", padx=(6, 14), pady=10)

        ctk.CTkButton(
            actions,
            text="↻  Làm mới",
            height=34,
            width=110,
            command=self._refresh_history_ui,
        ).pack(side="right", padx=6, pady=10)

        self.history_list = ctk.CTkScrollableFrame(frame, corner_radius=10)
        self.history_list.grid(row=2, column=0, sticky="nsew")
        self.history_list.grid_columnconfigure(0, weight=1)

    def _refresh_history_ui(self) -> None:
        hist = bot.load_history()
        total_attempts = int(hist.get("total_attempts", 0))
        total_runtime = int(hist.get("total_runtime_seconds", 0))
        last_at = str(hist.get("last_attempt_at", "")).strip()
        sessions = list(hist.get("sessions", []))

        self.hist_total_attempts[0].configure(text=str(total_attempts))
        self.hist_total_time[0].configure(text=bot.format_duration(total_runtime))
        self.hist_last_time[0].configure(text=last_at if last_at else "Chưa có")

        if not self._is_running():
            self.card_attempts[0].configure(text=f"0 (Tổng: {total_attempts})")
            self.card_attempts[1].configure(
                text=f"Gần nhất: {last_at}" if last_at else "Chưa chạy"
            )

        for child in self.history_list.winfo_children():
            child.destroy()

        if not sessions:
            ctk.CTkLabel(
                self.history_list,
                text="Chưa có dữ liệu lịch sử. Hãy chạy bot để bắt đầu ghi nhận.",
                font=ctk.CTkFont(size=13),
                text_color=("gray45", "gray60"),
            ).pack(pady=30)
            return

        badge_map = {
            "success": ("Thành công", "#4ADE80"),
            "stopped": ("Đã dừng", "#94A3B8"),
            "error": ("Gặp lỗi", "#F87171"),
            "running": ("Đang chạy", "#60A5FA"),
        }

        for idx, sess in enumerate(reversed(sessions[-50:])):
            row = ctk.CTkFrame(self.history_list, corner_radius=8)
            row.grid(row=idx, column=0, sticky="ew", padx=6, pady=4)
            row.grid_columnconfigure(1, weight=1)

            result_key = str(sess.get("result", "stopped"))
            badge_text, badge_color = badge_map.get(result_key, ("Đã dừng", "#94A3B8"))

            ctk.CTkLabel(
                row,
                text=f"● {badge_text}",
                font=ctk.CTkFont(size=12, weight="bold"),
                text_color=badge_color,
                width=110,
                anchor="w",
            ).grid(row=0, column=0, padx=(12, 8), pady=(10, 2), sticky="w")

            started = sess.get("started_at", "?")
            ended = sess.get("ended_at", "?")
            duration = bot.format_duration(int(sess.get("duration_seconds", 0)))
            attempts = int(sess.get("attempts", 0))

            ctk.CTkLabel(
                row,
                text=f"{started}  →  {ended}   ({duration})",
                font=ctk.CTkFont(size=12, weight="bold"),
                anchor="w",
            ).grid(row=0, column=1, padx=4, pady=(10, 2), sticky="w")

            ctk.CTkLabel(
                row,
                text=f"{attempts} lần thử",
                font=ctk.CTkFont(size=12, weight="bold"),
                text_color=("#1D4ED8", "#93C5FD"),
            ).grid(row=0, column=2, padx=(8, 12), pady=(10, 2), sticky="e")

            name = sess.get("display_name", "")
            shape = sess.get("shape", "")
            note = sess.get("note", "")
            sub_parts = [p for p in (name, shape, note) if p]
            ctk.CTkLabel(
                row,
                text=" • ".join(sub_parts) if sub_parts else "—",
                font=ctk.CTkFont(size=11),
                text_color=("gray40", "gray65"),
                anchor="w",
            ).grid(row=1, column=0, columnspan=3, padx=12, pady=(0, 8), sticky="w")

    def _clear_history_confirm(self) -> None:
        if messagebox.askyesno(
            "Xóa lịch sử",
            "Bạn có chắc muốn xóa toàn bộ lịch sử số lần thử và thời gian chạy?",
        ):
            bot.clear_history()
            self._refresh_history_ui()
            bot.logger.info("Đã xóa toàn bộ lịch sử chạy.")

    # ------------------------------------------------------------------
    # Tab 3: VPS Specs & Notifications
    # ------------------------------------------------------------------
    def _build_vps_tab(self) -> None:
        frame = ctk.CTkFrame(self.main_area, fg_color="transparent")
        frame.grid_columnconfigure(0, weight=1)
        frame.grid_rowconfigure(0, weight=1)
        self.frames["vps"] = frame

        scroll = ctk.CTkScrollableFrame(frame, corner_radius=10)
        scroll.grid(row=0, column=0, sticky="nsew")
        scroll.grid_columnconfigure(0, weight=1)

        # Hardware & retry
        sec1 = ctk.CTkFrame(scroll, corner_radius=10)
        sec1.grid(row=0, column=0, sticky="ew", padx=6, pady=(6, 12))
        sec1.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(
            sec1,
            text="1. Cấu hình phần cứng VPS & Chu kỳ thử lại",
            font=ctk.CTkFont(size=15, weight="bold"),
        ).grid(row=0, column=0, columnspan=3, padx=14, pady=(12, 8), sticky="w")

        self._add_form_row(sec1, 1, "DISPLAY_NAME", self.env_vars["DISPLAY_NAME"])

        ctk.CTkLabel(sec1, text="SHAPE", font=ctk.CTkFont(size=12, weight="bold")).grid(
            row=2, column=0, padx=(14, 10), pady=6, sticky="w"
        )
        shape_combo = ctk.CTkComboBox(
            sec1,
            variable=self.env_vars["SHAPE"],
            values=["VM.Standard.A1.Flex", "VM.Standard.E2.1.Micro"],
            height=34,
        )
        shape_combo.grid(row=2, column=1, columnspan=2, padx=(0, 14), pady=6, sticky="ew")

        self._add_form_row(sec1, 3, "OCPUS", self.env_vars["OCPUS"])
        self._add_form_row(sec1, 4, "MEMORY_IN_GBS", self.env_vars["MEMORY_IN_GBS"])
        self._add_form_row(
            sec1, 5, "BOOT_VOLUME_SIZE_IN_GBS", self.env_vars["BOOT_VOLUME_SIZE_IN_GBS"]
        )
        self._add_form_row(
            sec1, 6, "RETRY_INTERVAL_SECONDS", self.env_vars["RETRY_INTERVAL_SECONDS"]
        )
        self._add_form_row(
            sec1, 7, "RETRY_JITTER_SECONDS", self.env_vars["RETRY_JITTER_SECONDS"]
        )

        # Notifications
        sec2 = ctk.CTkFrame(scroll, corner_radius=10)
        sec2.grid(row=1, column=0, sticky="ew", padx=6, pady=(0, 10))
        sec2.grid_columnconfigure(1, weight=1)

        hdr2 = ctk.CTkFrame(sec2, fg_color="transparent")
        hdr2.grid(row=0, column=0, columnspan=3, sticky="ew", padx=14, pady=(12, 8))
        ctk.CTkLabel(
            hdr2,
            text="2. Thông báo Telegram / Discord (Tùy chọn)",
            font=ctk.CTkFont(size=15, weight="bold"),
        ).pack(side="left")

        ctk.CTkButton(
            hdr2,
            text="🔔  Gửi thử thông báo",
            height=30,
            width=160,
            command=self._test_notify_async,
        ).pack(side="right")

        self._add_form_row(
            sec2,
            1,
            "TELEGRAM_BOT_TOKEN",
            self.env_vars["TELEGRAM_BOT_TOKEN"],
            is_secret=True,
        )
        self._add_form_row(
            sec2, 2, "TELEGRAM_CHAT_ID", self.env_vars["TELEGRAM_CHAT_ID"]
        )
        self._add_form_row(
            sec2,
            3,
            "DISCORD_WEBHOOK_URL",
            self.env_vars["DISCORD_WEBHOOK_URL"],
            is_secret=True,
        )

        save_bar = ctk.CTkFrame(frame, fg_color="transparent")
        save_bar.grid(row=1, column=0, sticky="ew", pady=(10, 0))
        self.vps_save_status = ctk.CTkLabel(
            save_bar, text="", font=ctk.CTkFont(size=12, weight="bold")
        )
        self.vps_save_status.pack(side="left", padx=6)

        ctk.CTkButton(
            save_bar,
            text="💾  Lưu cấu hình (.env)",
            height=40,
            width=200,
            font=ctk.CTkFont(size=14, weight="bold"),
            fg_color=("#16A34A", "#15803D"),
            hover_color=("#15803D", "#166534"),
            command=self._save_env_from_ui,
        ).pack(side="right")

    # ------------------------------------------------------------------
    # Tab 4: Run History
    # ------------------------------------------------------------------
    def _build_history_tab(self) -> None:
        frame = ctk.CTkFrame(self.main_area, fg_color="transparent")
        frame.grid_columnconfigure(0, weight=1)
        frame.grid_rowconfigure(2, weight=1)
        self.frames["history"] = frame

        cards_row = ctk.CTkFrame(frame, fg_color="transparent")
        cards_row.grid(row=0, column=0, sticky="ew", pady=(0, 14))
        cards_row.grid_columnconfigure((0, 1, 2), weight=1, uniform="hstat")

        self.hist_total_attempts = self._make_stat_card(
            cards_row, 0, "TỔNG SỐ LẦN THỬ", "0", "Tích lũy tất cả phiên"
        )
        self.hist_total_time = self._make_stat_card(
            cards_row, 1, "TỔNG THỜI GIAN CANH", "0s", "Tổng thời gian đã chạy"
        )
        self.hist_last_time = self._make_stat_card(
            cards_row, 2, "LẦN THỬ GẦN NHẤT", "Chưa có", "Lưu tự động tại history.json"
        )

        actions = ctk.CTkFrame(frame, corner_radius=10)
        actions.grid(row=1, column=0, sticky="ew", pady=(0, 14))

        ctk.CTkLabel(
            actions,
            text="Lịch sử các phiên chạy gần đây (tối đa 100 phiên)",
            font=ctk.CTkFont(size=13, weight="bold"),
        ).pack(side="left", padx=14, pady=12)

        ctk.CTkButton(
            actions,
            text="🗑  Xóa lịch sử",
            height=34,
            width=120,
            fg_color=("#DC2626", "#B91C1C"),
            hover_color=("#B91C1C", "#991B1B"),
            command=self._clear_history_confirm,
        ).pack(side="right", padx=(6, 14), pady=10)

        ctk.CTkButton(
            actions,
            text="↻  Làm mới",
            height=34,
            width=110,
            command=self._refresh_history_ui,
        ).pack(side="right", padx=6, pady=10)

        self.history_list = ctk.CTkScrollableFrame(frame, corner_radius=10)
        self.history_list.grid(row=2, column=0, sticky="nsew")
        self.history_list.grid_columnconfigure(0, weight=1)

    def _refresh_history_ui(self) -> None:
        hist = bot.load_history()
        total_attempts = int(hist.get("total_attempts", 0))
        total_runtime = int(hist.get("total_runtime_seconds", 0))
        last_at = str(hist.get("last_attempt_at", "")).strip()
        sessions = list(hist.get("sessions", []))

        self.hist_total_attempts[0].configure(text=str(total_attempts))
        self.hist_total_time[0].configure(text=bot.format_duration(total_runtime))
        self.hist_last_time[0].configure(text=last_at if last_at else "Chưa có")

        if not self._is_running():
            self.card_attempts[0].configure(text=f"0 (Tổng: {total_attempts})")
            self.card_attempts[1].configure(
                text=f"Gần nhất: {last_at}" if last_at else "Chưa chạy"
            )

        for child in self.history_list.winfo_children():
            child.destroy()

        if not sessions:
            ctk.CTkLabel(
                self.history_list,
                text="Chưa có dữ liệu lịch sử. Hãy chạy bot để bắt đầu ghi nhận.",
                font=ctk.CTkFont(size=13),
                text_color=("gray45", "gray60"),
            ).pack(pady=30)
            return

        badge_map = {
            "success": ("Thành công", "#4ADE80"),
            "stopped": ("Đã dừng", "#94A3B8"),
            "error": ("Gặp lỗi", "#F87171"),
            "running": ("Đang chạy", "#60A5FA"),
        }

        for idx, sess in enumerate(reversed(sessions[-50:])):
            row = ctk.CTkFrame(self.history_list, corner_radius=8)
            row.grid(row=idx, column=0, sticky="ew", padx=6, pady=4)
            row.grid_columnconfigure(1, weight=1)

            result_key = str(sess.get("result", "stopped"))
            badge_text, badge_color = badge_map.get(result_key, ("Đã dừng", "#94A3B8"))

            ctk.CTkLabel(
                row,
                text=f"● {badge_text}",
                font=ctk.CTkFont(size=12, weight="bold"),
                text_color=badge_color,
                width=110,
                anchor="w",
            ).grid(row=0, column=0, padx=(12, 8), pady=(10, 2), sticky="w")

            started = sess.get("started_at", "?")
            ended = sess.get("ended_at", "?")
            duration = bot.format_duration(int(sess.get("duration_seconds", 0)))
            attempts = int(sess.get("attempts", 0))

            ctk.CTkLabel(
                row,
                text=f"{started}  →  {ended}   ({duration})",
                font=ctk.CTkFont(size=12, weight="bold"),
                anchor="w",
            ).grid(row=0, column=1, padx=4, pady=(10, 2), sticky="w")

            ctk.CTkLabel(
                row,
                text=f"{attempts} lần thử",
                font=ctk.CTkFont(size=12, weight="bold"),
                text_color=("#1D4ED8", "#93C5FD"),
            ).grid(row=0, column=2, padx=(8, 12), pady=(10, 2), sticky="e")

            name = sess.get("display_name", "")
            shape = sess.get("shape", "")
            note = sess.get("note", "")
            sub_parts = [p for p in (name, shape, note) if p]
            ctk.CTkLabel(
                row,
                text=" • ".join(sub_parts) if sub_parts else "—",
                font=ctk.CTkFont(size=11),
                text_color=("gray40", "gray65"),
                anchor="w",
            ).grid(row=1, column=0, columnspan=3, padx=12, pady=(0, 8), sticky="w")

    def _clear_history_confirm(self) -> None:
        if messagebox.askyesno(
            "Xóa lịch sử",
            "Bạn có chắc muốn xóa toàn bộ lịch sử số lần thử và thời gian chạy?",
        ):
            bot.clear_history()
            self._refresh_history_ui()
            bot.logger.info("Đã xóa toàn bộ lịch sử chạy.")

    def _add_form_row(
        self,
        parent: ctk.CTkFrame,
        row: int,
        label: str,
        var: tk.StringVar,
        placeholder: str = "",
        browse_cmd=None,
        is_secret: bool = False,
    ) -> ctk.CTkEntry:
        ctk.CTkLabel(
            parent,
            text=label,
            font=ctk.CTkFont(size=12, weight="bold"),
            width=195,
            anchor="w",
        ).grid(row=row, column=0, padx=(14, 10), pady=6, sticky="w")

        entry = ctk.CTkEntry(
            parent,
            textvariable=var,
            placeholder_text=placeholder,
            height=34,
            show="•" if is_secret else "",
        )
        has_extra = browse_cmd is not None or is_secret
        entry.grid(
            row=row,
            column=1,
            columnspan=1 if has_extra else 2,
            padx=(0, 8 if has_extra else 14),
            pady=6,
            sticky="ew",
        )

        if has_extra:
            btn_wrap = ctk.CTkFrame(parent, fg_color="transparent")
            btn_wrap.grid(row=row, column=2, padx=(0, 14), pady=6, sticky="e")
            if is_secret:
                toggle_btn = ctk.CTkButton(
                    btn_wrap,
                    text="Hiện",
                    width=56,
                    height=32,
                    fg_color=("gray75", "gray28"),
                    hover_color=("gray65", "gray36"),
                    text_color=("gray10", "gray90"),
                )
                toggle_btn.configure(
                    command=lambda e=entry, b=toggle_btn: self._toggle_secret(e, b)
                )
                toggle_btn.pack(side="left", padx=(0, 4 if browse_cmd else 0))
            if browse_cmd is not None:
                ctk.CTkButton(
                    btn_wrap,
                    text="Chọn...",
                    width=74,
                    height=32,
                    command=browse_cmd,
                ).pack(side="left")

        return entry

    @staticmethod
    def _toggle_secret(entry: ctk.CTkEntry, btn: ctk.CTkButton) -> None:
        if entry.cget("show") == "•":
            entry.configure(show="")
            btn.configure(text="Ẩn")
        else:
            entry.configure(show="•")
            btn.configure(text="Hiện")

    # ------------------------------------------------------------------
    # Config & Key Persistence
    # ------------------------------------------------------------------
    def _load_env_into_ui(self) -> None:
        data = read_env_dict()
        for key, val in data.items():
            if key in self.env_vars:
                self.env_vars[key].set(val)
        self._refresh_spec_card()

    def _refresh_spec_card(self) -> None:
        shape = self.env_vars["SHAPE"].get().strip() or "VM.Standard.A1.Flex"
        ocpus = self.env_vars["OCPUS"].get().strip() or "2"
        ram = self.env_vars["MEMORY_IN_GBS"].get().strip() or "12"
        boot = self.env_vars["BOOT_VOLUME_SIZE_IN_GBS"].get().strip() or "50"
        name = self.env_vars["DISPLAY_NAME"].get().strip() or "free-vps"
        self.card_spec[0].configure(text=shape)
        self.card_spec[1].configure(
            text=f"{name} • {ocpus} OCPU / {ram} GB / {boot} GB Boot"
        )

    def _save_env_from_ui(self) -> None:
        values = {k: v.get() for k, v in self.env_vars.items()}
        try:
            write_env_dict(values)
            self._refresh_spec_card()
            msg = f"✓ Đã lưu cấu hình vào {ENV_PATH.name}"
            self.keys_save_status.configure(text=msg, text_color=("#15803D", "#4ADE80"))
            self.vps_save_status.configure(text=msg, text_color=("#15803D", "#4ADE80"))
            bot.logger.info("Đã lưu cấu hình mới vào .env")
        except Exception as exc:
            messagebox.showerror("Lỗi lưu .env", str(exc))

    def _load_oci_config_into_ui(self, silent: bool = False) -> None:
        cfg_path = Path(
            os.path.expanduser(self.env_vars["OCI_CONFIG_FILE"].get().strip() or "~/.oci/config")
        )
        profile = self.env_vars["OCI_PROFILE"].get().strip() or "DEFAULT"
        if not cfg_path.exists():
            if not silent:
                messagebox.showwarning(
                    "Chưa có file OCI config",
                    f"Không tìm thấy file:\n{cfg_path}\n\nBạn có thể nhập thông tin và bấm 'Lưu ~/.oci/config & Private Key'.",
                )
            return

        parser = configparser.ConfigParser()
        try:
            parser.read(cfg_path, encoding="utf-8")
            if profile not in parser:
                if not silent:
                    messagebox.showwarning(
                        "Không tìm thấy Profile",
                        f"Profile [{profile}] không tồn tại trong {cfg_path}.",
                    )
                return
            sec = parser[profile]
            for key in self.oci_vars:
                if key in sec:
                    self.oci_vars[key].set(sec[key])
            if not silent:
                bot.logger.info("Đã nạp OCI config [%s] từ %s", profile, cfg_path)
        except Exception as exc:
            if not silent:
                messagebox.showerror("Lỗi đọc OCI config", str(exc))

    def _save_oci_config_and_key(self) -> None:
        cfg_path = Path(
            os.path.expanduser(self.env_vars["OCI_CONFIG_FILE"].get().strip() or "~/.oci/config")
        )
        profile = self.env_vars["OCI_PROFILE"].get().strip() or "DEFAULT"

        user = self.oci_vars["user"].get().strip()
        fingerprint = self.oci_vars["fingerprint"].get().strip()
        tenancy = self.oci_vars["tenancy"].get().strip()
        region = self.oci_vars["region"].get().strip()
        key_file_raw = self.oci_vars["key_file"].get().strip() or "~/.oci/oci_api_key.pem"
        pem_content = self.pem_textbox.get("1.0", "end").strip()

        if not all([user, fingerprint, tenancy, region]):
            messagebox.showwarning(
                "Thiếu thông tin",
                "Vui lòng điền đủ User OCID, Fingerprint, Tenancy OCID và Region.",
            )
            return

        key_file_path = Path(os.path.expanduser(key_file_raw))
        try:
            cfg_path.parent.mkdir(parents=True, exist_ok=True)
            if pem_content:
                key_file_path.parent.mkdir(parents=True, exist_ok=True)
                key_file_path.write_text(pem_content + "\n", encoding="utf-8")
                self.pem_textbox.delete("1.0", "end")
                self.oci_vars["key_file"].set(str(key_file_path))

            parser = configparser.ConfigParser()
            if cfg_path.exists():
                parser.read(cfg_path, encoding="utf-8")
            parser[profile] = {
                "user": user,
                "fingerprint": fingerprint,
                "tenancy": tenancy,
                "region": region,
                "key_file": str(key_file_path),
            }
            with cfg_path.open("w", encoding="utf-8") as fh:
                parser.write(fh)

            # Convenience: auto-fill COMPARTMENT_ID if still empty/placeholder
            comp = self.env_vars["COMPARTMENT_ID"].get().strip()
            if not comp or "xxxx" in comp:
                self.env_vars["COMPARTMENT_ID"].set(tenancy)

            bot.logger.info("Đã lưu OCI config [%s] tại %s", profile, cfg_path)
            messagebox.showinfo(
                "Thành công",
                f"Đã lưu profile [{profile}] vào:\n{cfg_path}",
            )
        except Exception as exc:
            messagebox.showerror("Lỗi lưu OCI config", str(exc))

    def _open_paste_config_dialog(self) -> None:
        dialog = ctk.CTkToplevel(self)
        dialog.title("Dán OCI Configuration File Preview")
        dialog.geometry("580x380")
        dialog.grab_set()

        ctk.CTkLabel(
            dialog,
            text="Dán đoạn Configuration file preview từ Oracle Cloud Console:",
            font=ctk.CTkFont(size=13, weight="bold"),
        ).pack(anchor="w", padx=16, pady=(14, 6))

        textbox = ctk.CTkTextbox(
            dialog, font=ctk.CTkFont(family="Consolas", size=12), corner_radius=8
        )
        textbox.pack(fill="both", expand=True, padx=16, pady=(0, 12))

        def apply_preview() -> None:
            raw = textbox.get("1.0", "end")
            prof_match = re.search(r"^\s*\[([^\]]+)\]\s*$", raw, re.MULTILINE)
            if prof_match:
                self.env_vars["OCI_PROFILE"].set(prof_match.group(1).strip())
            for key in ("user", "fingerprint", "tenancy", "region", "key_file"):
                m = re.search(rf"^\s*{key}\s*=\s*(.+)$", raw, re.MULTILINE)
                if m:
                    self.oci_vars[key].set(m.group(1).strip())
            dialog.destroy()
            bot.logger.info("Đã phân tích đoạn OCI Config Preview vào biểu mẫu.")

        ctk.CTkButton(
            dialog,
            text="Áp dụng vào biểu mẫu",
            height=36,
            font=ctk.CTkFont(size=13, weight="bold"),
            command=apply_preview,
        ).pack(anchor="e", padx=16, pady=(0, 14))

    # ------------------------------------------------------------------
    # File Browsers
    # ------------------------------------------------------------------
    def _browse_oci_config(self) -> None:
        path = filedialog.askopenfilename(
            title="Chọn file OCI config",
            initialdir=str(Path.home() / ".oci"),
        )
        if path:
            self.env_vars["OCI_CONFIG_FILE"].set(path)
            self._load_oci_config_into_ui(silent=False)

    def _browse_pem_file(self) -> None:
        path = filedialog.askopenfilename(
            title="Chọn Private Key (.pem)",
            initialdir=str(Path.home() / ".oci"),
            filetypes=[("PEM Private Key", "*.pem"), ("All files", "*.*")],
        )
        if path:
            self.oci_vars["key_file"].set(path)

    def _browse_ssh_pub(self) -> None:
        path = filedialog.askopenfilename(
            title="Chọn SSH Public Key (.pub)",
            initialdir=str(Path.home() / ".ssh"),
            filetypes=[("SSH Public Key", "*.pub"), ("All files", "*.*")],
        )
        if path:
            try:
                content = Path(path).read_text(encoding="utf-8").strip()
                self.env_vars["SSH_PUBLIC_KEY"].set(content)
            except Exception as exc:
                messagebox.showerror("Lỗi đọc SSH key", str(exc))

    # ------------------------------------------------------------------
    # Bot Control & Background Tasks
    # ------------------------------------------------------------------
    def _is_running(self) -> bool:
        return self.worker_thread is not None and self.worker_thread.is_alive()

    def _toggle_bot(self) -> None:
        if self._is_running():
            self.stop_event.set()
            self.btn_toggle.configure(state="disabled", text="Đang dừng...")
            self._set_status_badge("Đang dừng...", "#FBBF24", "Đang chờ luồng kết thúc")
            return

        self._save_env_from_ui()
        try:
            cfg = bot.load_config(str(ENV_PATH))
            oci_cfg = oci.config.from_file(cfg.oci_config_file, cfg.oci_profile)
            oci.config.validate_config(oci_cfg)
        except Exception as exc:
            messagebox.showerror("Lỗi cấu hình", str(exc))
            bot.logger.error("Lỗi cấu hình trước khi chạy: %s", exc)
            return

        self.stop_event.clear()
        self.countdown_remaining = 0
        self.btn_toggle.configure(
            text="■  Dừng bot",
            fg_color=("#DC2626", "#B91C1C"),
            hover_color=("#B91C1C", "#991B1B"),
        )
        self.btn_check.configure(state="disabled")
        self._set_status_badge("Đang chạy", "#4ADE80", "Đang kết nối Oracle Cloud...")

        def worker() -> None:
            try:
                bot.run_sniper(
                    cfg,
                    oci_cfg,
                    stop_event=self.stop_event,
                    on_status=lambda payload: self.status_queue.put(payload),
                )
            except Exception as exc:
                bot.logger.error("Lỗi không mong muốn: %s", exc)
                self.status_queue.put({"state": "error", "message": str(exc)})
            finally:
                self.status_queue.put({"state": "finished"})

        self.worker_thread = threading.Thread(target=worker, daemon=True)
        self.worker_thread.start()

    def _run_check_async(self) -> None:
        if self._is_running():
            return
        self._save_env_from_ui()
        self.btn_check.configure(state="disabled", text="Đang kiểm tra...")
        self._set_status_badge("Đang kiểm tra", "#60A5FA", "Đang xác thực OCI API...")

        def worker() -> None:
            try:
                cfg = bot.load_config(str(ENV_PATH))
                oci_cfg = oci.config.from_file(cfg.oci_config_file, cfg.oci_profile)
                oci.config.validate_config(oci_cfg)
                identity_client = oci.identity.IdentityClient(oci_cfg)
                compute_client = oci.core.ComputeClient(oci_cfg)
                network_client = oci.core.VirtualNetworkClient(oci_cfg)
                bot.run_check(oci_cfg, identity_client, compute_client, network_client, cfg)
                self.status_queue.put({"state": "check_ok"})
            except Exception as exc:
                bot.logger.error("Kiểm tra thất bại: %s", exc)
                self.status_queue.put({"state": "check_err", "message": str(exc)})

        threading.Thread(target=worker, daemon=True).start()

    def _test_notify_async(self) -> None:
        self._save_env_from_ui()

        def worker() -> None:
            try:
                cfg = bot.load_config(str(ENV_PATH))
                bot.notify(cfg, "[Oracle Bot] Tin nhắn kiểm tra từ giao diện GUI!")
                bot.logger.info("Đã gửi thông báo thử nghiệm (kiểm tra Telegram/Discord).")
            except Exception as exc:
                bot.logger.warning("Không thể gửi thử thông báo: %s", exc)

        threading.Thread(target=worker, daemon=True).start()

    # ------------------------------------------------------------------
    # Queue Polling & UI Updates
    # ------------------------------------------------------------------
    def _poll_queues(self) -> None:
        while not self.log_queue.empty():
            level, msg = self.log_queue.get_nowait()
            tag = "SUCCESS" if "THÀNH CÔNG" in msg or "sẵn sàng!" in msg else level
            if tag not in ("INFO", "WARNING", "ERROR", "SUCCESS"):
                tag = "INFO"
            self._append_log(msg, tag)

        while not self.status_queue.empty():
            payload = self.status_queue.get_nowait()
            self._handle_status(payload)

        self.after(100, self._poll_queues)

    def _handle_status(self, payload: dict) -> None:
        state = payload.get("state")
        attempt = payload.get("attempt")
        total_attempts = payload.get("total_attempts")
        elapsed_seconds = payload.get("elapsed_seconds")
        if attempt is not None:
            ad = payload.get("ad", "")
            if total_attempts is not None:
                self.card_attempts[0].configure(text=f"{attempt} (Tổng: {total_attempts})")
            else:
                self.card_attempts[0].configure(text=str(attempt))
            sub_parts = []
            if ad:
                sub_parts.append(f"AD: {ad}")
            if elapsed_seconds is not None:
                sub_parts.append(f"Đã chạy: {bot.format_duration(int(elapsed_seconds))}")
            if sub_parts:
                self.card_attempts[1].configure(text=" • ".join(sub_parts))

        if state in ("running", "success", "error", "stopped", "finished"):
            self._refresh_history_ui()

        if state == "running":
            self.countdown_remaining = 0
            self._set_status_badge("Đang thử tạo", "#4ADE80", f"Đang gọi API tại {payload.get('ad', '')}")
        elif state == "sleeping":
            wait_sec = int(payload.get("wait_seconds", 0))
            self.countdown_remaining = wait_sec
            self._set_status_badge("Đang nghỉ", "#FBBF24", f"Thử lại sau {wait_sec}s")
        elif state == "success":
            self.countdown_remaining = 0
            self._set_status_badge("Thành công!", "#4ADE80", "Đã có VPS — kiểm tra log/IP")
        elif state == "error":
            self.countdown_remaining = 0
            self._set_status_badge("Gặp lỗi", "#F87171", "Kiểm tra lại cấu hình trong log")
        elif state == "stopped":
            self.countdown_remaining = 0
            self._set_status_badge("Đã dừng", "#94A3B8", "Người dùng đã dừng bot")
        elif state == "finished":
            self.countdown_remaining = 0
            self.btn_toggle.configure(
                state="normal",
                text="▶  Bắt đầu canh VPS",
                fg_color=("#16A34A", "#15803D"),
                hover_color=("#15803D", "#166534"),
            )
            self.btn_check.configure(state="normal")
        elif state == "check_ok":
            self.btn_check.configure(state="normal", text="✓  Kiểm tra cấu hình")
            self._set_status_badge("Sẵn sàng", "#4ADE80", "Cấu hình OCI hợp lệ!")
        elif state == "check_err":
            self.btn_check.configure(state="normal", text="✓  Kiểm tra cấu hình")
            self._set_status_badge("Lỗi cấu hình", "#F87171", "Xem chi tiết trong log")

    def _tick_countdown(self) -> None:
        if self.countdown_remaining > 0 and self._is_running():
            self.countdown_remaining -= 1
            self.card_status[1].configure(text=f"Thử lại sau {self.countdown_remaining}s")
        self.after(1000, self._tick_countdown)

    def _set_status_badge(self, title: str, color: str, sub: str) -> None:
        self.card_status[0].configure(text=title, text_color=color)
        self.card_status[1].configure(text=sub)
        self.sidebar_status_pill.configure(text=f"● {title}", text_color=color)

    def _append_log(self, text: str, tag: str) -> None:
        self.log_text.configure(state="normal")
        self.log_text.insert("end", text + "\n", tag)
        self.log_text.configure(state="disabled")
        if self.auto_scroll_var.get():
            self.log_text.see("end")

    def _clear_log(self) -> None:
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.configure(state="disabled")

    def _on_close(self) -> None:
        if self._is_running():
            if not messagebox.askyesno(
                "Đang chạy bot",
                "Bot vẫn đang chạy. Bạn có chắc muốn dừng và thoát?",
            ):
                return
            self.stop_event.set()
        self.destroy()


if __name__ == "__main__":
    app = OracleBotApp()
    app.mainloop()
