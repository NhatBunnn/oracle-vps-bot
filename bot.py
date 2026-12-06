import argparse
import json
import logging
import os
import random
import sys
import threading
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable, Dict, List, Optional

import oci
import requests
from dotenv import load_dotenv

from i18n import set_lang, tr


def setup_logging() -> logging.Logger:
    """Configure console and file logging with UTF-8 encoding."""
    logger = logging.getLogger("oracle_bot")
    logger.setLevel(logging.INFO)
    if logger.handlers:
        return logger

    formatter = logging.Formatter(
        "%(asctime)s [%(levelname)s] %(message)s", datefmt="%Y-%m-%d %H:%M:%S"
    )

    if sys.stdout is not None:
        console_handler = logging.StreamHandler(sys.stdout)
        console_handler.setFormatter(formatter)
        logger.addHandler(console_handler)

    file_handler = logging.FileHandler("bot.log", encoding="utf-8")
    file_handler.setFormatter(formatter)
    logger.addHandler(file_handler)

    return logger


logger = setup_logging()


@dataclass
class BotConfig:
    oci_config_file: str
    oci_profile: str
    compartment_id: str
    availability_domain: str
    subnet_id: str
    image_id: str
    ssh_public_key: str
    display_name: str
    shape: str
    ocpus: float
    memory_in_gbs: float
    boot_volume_size_in_gbs: int
    retry_interval_seconds: int
    retry_jitter_seconds: int
    telegram_bot_token: str
    telegram_chat_id: str
    discord_webhook_url: str


def _require_env(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value or "xxxx" in value:
        raise ValueError(tr("bot_missing_env", name=name))
    return value


def load_config(dotenv_path: Optional[str] = None) -> BotConfig:
    """Load and validate configuration from .env file."""
    load_dotenv(dotenv_path=dotenv_path, override=True)
    set_lang(os.getenv("APP_LANG", "en"))

    return BotConfig(
        oci_config_file=os.path.expanduser(
            os.getenv("OCI_CONFIG_FILE", "~/.oci/config").strip()
        ),
        oci_profile=os.getenv("OCI_PROFILE", "DEFAULT").strip(),
        compartment_id=_require_env("COMPARTMENT_ID"),
        availability_domain=os.getenv("AVAILABILITY_DOMAIN", "AUTO").strip(),
        subnet_id=_require_env("SUBNET_ID"),
        image_id=_require_env("IMAGE_ID"),
        ssh_public_key=_require_env("SSH_PUBLIC_KEY"),
        display_name=os.getenv("DISPLAY_NAME", "free-vps-singapore").strip(),
        shape=os.getenv("SHAPE", "VM.Standard.A1.Flex").strip(),
        ocpus=float(os.getenv("OCPUS", "2")),
        memory_in_gbs=float(os.getenv("MEMORY_IN_GBS", "12")),
        boot_volume_size_in_gbs=int(os.getenv("BOOT_VOLUME_SIZE_IN_GBS", "50")),
        retry_interval_seconds=max(15, int(os.getenv("RETRY_INTERVAL_SECONDS", "90"))),
        retry_jitter_seconds=max(0, int(os.getenv("RETRY_JITTER_SECONDS", "15"))),
        telegram_bot_token=os.getenv("TELEGRAM_BOT_TOKEN", "").strip(),
        telegram_chat_id=os.getenv("TELEGRAM_CHAT_ID", "").strip(),
        discord_webhook_url=os.getenv("DISCORD_WEBHOOK_URL", "").strip(),
    )


def notify(cfg: BotConfig, message: str) -> None:
    """Send optional Telegram / Discord notifications."""
    if cfg.telegram_bot_token and cfg.telegram_chat_id:
        try:
            url = f"https://api.telegram.org/bot{cfg.telegram_bot_token}/sendMessage"
            requests.post(
                url,
                json={"chat_id": cfg.telegram_chat_id, "text": message},
                timeout=10,
            )
        except Exception as exc:
            logger.warning(tr("bot_tg_fail", exc=exc))

    if cfg.discord_webhook_url:
        try:
            requests.post(
                cfg.discord_webhook_url,
                json={"content": message},
                timeout=10,
            )
        except Exception as exc:
            logger.warning(tr("bot_discord_fail", exc=exc))


def get_availability_domains(
    identity_client: oci.identity.IdentityClient, cfg: BotConfig
) -> List[str]:
    """Return list of Availability Domains to try."""
    if cfg.availability_domain.upper() != "AUTO":
        ads = [ad.strip() for ad in cfg.availability_domain.split(",") if ad.strip()]
        if ads:
            return ads

    resp = identity_client.list_availability_domains(cfg.compartment_id)
    ads = [ad.name for ad in resp.data]
    if not ads:
        raise RuntimeError(tr("bot_no_ad"))
    return ads


def find_existing_instance(
    compute_client: oci.core.ComputeClient, cfg: BotConfig
) -> Optional[oci.core.models.Instance]:
    """Check if an instance with the same display_name already exists and is active."""
    active_states = {"PROVISIONING", "STARTING", "RUNNING", "STOPPING", "STOPPED"}
    instances = compute_client.list_instances(
        compartment_id=cfg.compartment_id, display_name=cfg.display_name
    ).data
    for inst in instances:
        if inst.lifecycle_state in active_states:
            return inst
    return None


def build_launch_details(
    cfg: BotConfig, availability_domain: str
) -> oci.core.models.LaunchInstanceDetails:
    """Build LaunchInstanceDetails payload for OCI Compute."""
    source_details = oci.core.models.InstanceSourceViaImageDetails(
        source_type="image",
        image_id=cfg.image_id,
        boot_volume_size_in_gbs=cfg.boot_volume_size_in_gbs,
    )

    create_vnic_details = oci.core.models.CreateVnicDetails(
        subnet_id=cfg.subnet_id,
        assign_public_ip=True,
    )

    shape_config = None
    if "Flex" in cfg.shape:
        shape_config = oci.core.models.LaunchInstanceShapeConfigDetails(
            ocpus=cfg.ocpus,
            memory_in_gbs=cfg.memory_in_gbs,
        )

    return oci.core.models.LaunchInstanceDetails(
        compartment_id=cfg.compartment_id,
        availability_domain=availability_domain,
        shape=cfg.shape,
        display_name=cfg.display_name,
        source_details=source_details,
        create_vnic_details=create_vnic_details,
        shape_config=shape_config,
        metadata={"ssh_authorized_keys": cfg.ssh_public_key},
    )


def get_public_ip(
    compute_client: oci.core.ComputeClient,
    network_client: oci.core.VirtualNetworkClient,
    compartment_id: str,
    instance_id: str,
) -> Optional[str]:
    """Best-effort lookup of the instance's public IP after creation."""
    for _ in range(6):
        try:
            attachments = compute_client.list_vnic_attachments(
                compartment_id=compartment_id, instance_id=instance_id
            ).data
            for att in attachments:
                if att.vnic_id:
                    vnic = network_client.get_vnic(att.vnic_id).data
                    if vnic.public_ip:
                        return vnic.public_ip
        except Exception:
            pass
        time.sleep(5)
    return None


def run_check(
    oci_cfg: dict,
    identity_client: oci.identity.IdentityClient,
    compute_client: oci.core.ComputeClient,
    network_client: oci.core.VirtualNetworkClient,
    cfg: BotConfig,
) -> None:
    """Validate OCI credentials, ADs, Subnet, Image, and existing instances."""
    logger.info(tr("bot_check_connecting", region=oci_cfg.get("region")))
    ads = get_availability_domains(identity_client, cfg)
    logger.info(tr("bot_check_ads", ads=", ".join(ads)))

    subnet = network_client.get_subnet(cfg.subnet_id).data
    logger.info(tr("bot_check_subnet", name=subnet.display_name, cidr=subnet.cidr_block))

    image = compute_client.get_image(cfg.image_id).data
    logger.info(tr("bot_check_image", name=image.display_name, os=image.operating_system))

    existing = find_existing_instance(compute_client, cfg)
    if existing:
        logger.warning(
            tr(
                "bot_check_existing",
                name=existing.display_name,
                ocid=existing.id,
                state=existing.lifecycle_state,
            )
        )
    else:
        logger.info(tr("bot_check_ready", name=cfg.display_name))


def is_retryable_error(err: oci.exceptions.ServiceError) -> bool:
    """Return True if the OCI ServiceError is capacity/rate-limit related."""
    msg = (err.message or "").lower()
    code = (err.code or "").lower()
    if err.status == 429 or "toomanyrequests" in code:
        return True
    if err.status == 500 and (
        "out of host capacity" in msg
        or "out of capacity" in msg
        or "internalerror" in code
    ):
        return True
    if "capacity" in msg:
        return True
    return False


HISTORY_PATH = Path(__file__).resolve().parent / "history.json"


def _now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def format_duration(seconds: int) -> str:
    """Format elapsed seconds into a human-readable string."""
    seconds = max(0, int(seconds))
    hours, rem = divmod(seconds, 3600)
    minutes, secs = divmod(rem, 60)
    if hours > 0:
        return f"{hours}h {minutes:02d}m {secs:02d}s"
    if minutes > 0:
        return f"{minutes}m {secs:02d}s"
    return f"{secs}s"


def load_history() -> Dict[str, object]:
    """Load persistent attempt and runtime history from history.json."""
    default: Dict[str, object] = {
        "total_attempts": 0,
        "total_runtime_seconds": 0,
        "last_attempt_at": "",
        "sessions": [],
    }
    if not HISTORY_PATH.exists():
        return default
    try:
        data = json.loads(HISTORY_PATH.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return default
        return {
            "total_attempts": int(data.get("total_attempts", 0)),
            "total_runtime_seconds": int(data.get("total_runtime_seconds", 0)),
            "last_attempt_at": str(data.get("last_attempt_at", "")),
            "sessions": list(data.get("sessions", [])),
        }
    except Exception:
        return default


def save_history(history: Dict[str, object]) -> None:
    """Persist attempt and runtime history to history.json."""
    try:
        HISTORY_PATH.write_text(
            json.dumps(history, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    except Exception as exc:
        logger.warning(tr("bot_history_save_fail", name=HISTORY_PATH.name, exc=exc))


def clear_history() -> None:
    """Reset history.json to empty defaults."""
    save_history(
        {
            "total_attempts": 0,
            "total_runtime_seconds": 0,
            "last_attempt_at": "",
            "sessions": [],
        }
    )


def _emit_status(
    on_status: Optional[Callable[[Dict[str, object]], None]], **payload: object
) -> None:
    if on_status is not None:
        try:
            on_status(payload)
        except Exception:
            pass


def run_sniper(
    cfg: BotConfig,
    oci_cfg: dict,
    stop_event: Optional[threading.Event] = None,
    on_status: Optional[Callable[[Dict[str, object]], None]] = None,
) -> bool:
    """Run the VPS sniper loop until success, fatal error, or stop_event is set."""
    stop = stop_event or threading.Event()
    identity_client = oci.identity.IdentityClient(oci_cfg)
    compute_client = oci.core.ComputeClient(oci_cfg)
    network_client = oci.core.VirtualNetworkClient(oci_cfg)

    ads = get_availability_domains(identity_client, cfg)
    logger.info(
        tr(
            "bot_sniper_start",
            name=cfg.display_name,
            shape=cfg.shape,
            ocpus=cfg.ocpus,
            ram=cfg.memory_in_gbs,
            ads=", ".join(ads),
        )
    )

    history = load_history()
    base_runtime = int(history.get("total_runtime_seconds", 0))
    session_start_ts = time.time()
    session_record: Dict[str, object] = {
        "started_at": _now_str(),
        "ended_at": _now_str(),
        "duration_seconds": 0,
        "attempts": 0,
        "result": "running",
        "display_name": cfg.display_name,
        "shape": cfg.shape,
        "note": "",
    }
    sessions = list(history.get("sessions", []))
    sessions.append(session_record)
    history["sessions"] = sessions[-100:]
    save_history(history)

    attempt = 0

    def _sync_history(result: str = "running", note: str = "") -> int:
        elapsed = int(time.time() - session_start_ts)
        session_record["ended_at"] = _now_str()
        session_record["duration_seconds"] = elapsed
        session_record["attempts"] = attempt
        session_record["result"] = result
        if note:
            session_record["note"] = note
        history["total_runtime_seconds"] = base_runtime + elapsed
        save_history(history)
        return elapsed

    while not stop.is_set():
        existing = find_existing_instance(compute_client, cfg)
        if existing:
            msg = tr(
                "bot_existing_stop",
                name=existing.display_name,
                ocid=existing.id,
                state=existing.lifecycle_state,
            )
            logger.info(msg)
            notify(cfg, msg)
            elapsed = _sync_history(
                "success", tr("bot_existing_note", state=existing.lifecycle_state)
            )
            _emit_status(
                on_status,
                state="success",
                attempt=attempt,
                total_attempts=history["total_attempts"],
                elapsed_seconds=elapsed,
                message=msg,
            )
            return True

        for ad in ads:
            if stop.is_set():
                break
            attempt += 1
            history["total_attempts"] = int(history.get("total_attempts", 0)) + 1
            history["last_attempt_at"] = _now_str()
            elapsed = _sync_history("running", f"AD: {ad}")

            logger.info(tr("bot_attempt_ad", attempt=attempt, ad=ad))
            _emit_status(
                on_status,
                state="running",
                attempt=attempt,
                total_attempts=history["total_attempts"],
                elapsed_seconds=elapsed,
                ad=ad,
            )
            try:
                details = build_launch_details(cfg, ad)
                resp = compute_client.launch_instance(details)
                inst = resp.data
                logger.info(tr("bot_launch_success_log", ocid=inst.id))

                public_ip = get_public_ip(
                    compute_client, network_client, cfg.compartment_id, inst.id
                )
                ip_text = public_ip if public_ip else tr("bot_ip_allocating")
                success_msg = tr(
                    "bot_launch_success_msg",
                    name=inst.display_name,
                    ad=ad,
                    shape=cfg.shape,
                    ocpus=cfg.ocpus,
                    ram=cfg.memory_in_gbs,
                    ip=ip_text,
                    ocid=inst.id,
                )
                logger.info(success_msg)
                notify(cfg, success_msg)
                elapsed = _sync_history("success", f"AD: {ad} | IP: {ip_text}")
                _emit_status(
                    on_status,
                    state="success",
                    attempt=attempt,
                    total_attempts=history["total_attempts"],
                    elapsed_seconds=elapsed,
                    ad=ad,
                    public_ip=ip_text,
                    message=success_msg,
                )
                return True

            except oci.exceptions.ServiceError as exc:
                if is_retryable_error(exc):
                    extra_wait = 60 if exc.status == 429 else 0
                    logger.warning(
                        tr("bot_no_capacity", status=exc.status, code=exc.code, msg=exc.message)
                    )
                    if extra_wait:
                        logger.warning(tr("bot_rate_limit", sec=extra_wait))
                        _emit_status(
                            on_status,
                            state="sleeping",
                            attempt=attempt,
                            total_attempts=history["total_attempts"],
                            wait_seconds=extra_wait,
                        )
                        if stop.wait(extra_wait):
                            break
                else:
                    err_msg = tr(
                        "bot_fatal_err",
                        status=exc.status,
                        code=exc.code,
                        msg=exc.message,
                    )
                    logger.error(err_msg)
                    notify(cfg, tr("bot_fatal_notify", err=err_msg))
                    elapsed = _sync_history("error", f"[{exc.status}] {exc.code}")
                    _emit_status(
                        on_status,
                        state="error",
                        attempt=attempt,
                        total_attempts=history["total_attempts"],
                        elapsed_seconds=elapsed,
                        message=err_msg,
                    )
                    return False
            except Exception as exc:
                logger.warning(tr("bot_network_err", exc=exc))

        if stop.is_set():
            break

        sleep_sec = cfg.retry_interval_seconds + random.randint(0, cfg.retry_jitter_seconds)
        logger.info(tr("bot_wait_next", sec=sleep_sec))
        _emit_status(
            on_status,
            state="sleeping",
            attempt=attempt,
            total_attempts=history["total_attempts"],
            wait_seconds=sleep_sec,
        )
        if stop.wait(sleep_sec):
            break

    logger.info(tr("bot_stopped_log"))
    elapsed = _sync_history("stopped", tr("bot_stopped_note"))
    _emit_status(
        on_status,
        state="stopped",
        attempt=attempt,
        total_attempts=history["total_attempts"],
        elapsed_seconds=elapsed,
    )
    return False


def main() -> None:
    load_dotenv(override=False)
    set_lang(os.getenv("APP_LANG", "en"))

    parser = argparse.ArgumentParser(description=tr("bot_cli_desc"))
    parser.add_argument(
        "--check",
        action="store_true",
        help=tr("bot_cli_check_help"),
    )
    parser.add_argument(
        "--lang",
        choices=("en", "vi"),
        default=None,
        help=tr("bot_cli_lang_help"),
    )
    args = parser.parse_args()

    try:
        cfg = load_config()
    except Exception as exc:
        if args.lang:
            set_lang(args.lang)
        logger.error(tr("bot_env_err", exc=exc))
        sys.exit(1)

    if args.lang:
        set_lang(args.lang)

    try:
        oci_cfg = oci.config.from_file(cfg.oci_config_file, cfg.oci_profile)
        oci.config.validate_config(oci_cfg)
    except Exception as exc:
        logger.error(tr("bot_oci_cfg_err", path=cfg.oci_config_file, exc=exc))
        sys.exit(1)

    if args.check:
        identity_client = oci.identity.IdentityClient(oci_cfg)
        compute_client = oci.core.ComputeClient(oci_cfg)
        network_client = oci.core.VirtualNetworkClient(oci_cfg)
        try:
            run_check(oci_cfg, identity_client, compute_client, network_client, cfg)
        except oci.exceptions.ServiceError as exc:
            logger.error(
                tr("bot_oci_api_err", status=exc.status, code=exc.code, msg=exc.message)
            )
            sys.exit(1)
        return

    ok = run_sniper(cfg, oci_cfg)
    if not ok:
        sys.exit(1)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        logger.info(tr("bot_ctrl_c"))
