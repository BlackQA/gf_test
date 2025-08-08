import logging
import csv
import re
import argparse
from urllib.parse import urlparse
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.chrome.options import Options
import time
import os

try:
    from fake_useragent import UserAgent
    _ua_provider_error = None
except Exception as e:
    UserAgent = None
    _ua_provider_error = e


def get_random_user_agent(default: str) -> str:
    if UserAgent is None:
        return default
    try:
        return UserAgent().random
    except Exception:
        return default


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
    handlers=[logging.FileHandler("phone_parser.log"), logging.StreamHandler()],
)
logger = logging.getLogger(__name__)
logging.getLogger("WDM").setLevel(logging.ERROR)


DEFAULT_DESKTOP_UA = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/126.0.0.0 Safari/537.36"
)
DEFAULT_MOBILE_UA = (
    "Mozilla/5.0 (Linux; Android 13; Pixel 7) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/126.0.0.0 Mobile Safari/537.36"
)


DEVICES = {
    "desktop": {
        "user_agent": get_random_user_agent(DEFAULT_DESKTOP_UA),
        "window_size": "1920,1080",
        "xpaths": {
            "phone": "//a[contains(@href, 'tel:')]",
        },
    },
    "mobile": {
        "user_agent": get_random_user_agent(DEFAULT_MOBILE_UA),
        "window_size": "360,800",
        "xpaths": {
            "phone": "//a[contains(@href, 'tel:')]",
        },
    },
}


def init_driver(device_type: str, headless: bool = True) -> webdriver.Chrome:
    config = DEVICES[device_type]
    chrome_options = Options()

    chrome_options.add_argument(f"--user-agent={config['user_agent']}")
    chrome_options.add_argument(f"--window-size={config['window_size']}")
    if headless:
        chrome_options.add_argument("--headless=new")
    chrome_options.add_argument("--no-sandbox")
    chrome_options.add_argument("--disable-dev-shm-usage")
    chrome_options.add_argument("--disable-gpu")

    # Prefer system chromium in docker-like envs
    if os.getenv("IN_DOCKER") == "true":
        # Common paths for Debian/Ubuntu images
        chromium_binary_candidates = [
            "/usr/bin/chromium",
            "/usr/bin/chromium-browser",
            "/usr/bin/google-chrome",
        ]
        for bin_path in chromium_binary_candidates:
            if os.path.exists(bin_path):
                chrome_options.binary_location = bin_path
                break
        # chromedriver usually at this path in CI images
        chromedriver_candidates = [
            "/usr/bin/chromedriver",
            "/usr/local/bin/chromedriver",
        ]
        driver_path = next((p for p in chromedriver_candidates if os.path.exists(p)), None)
        if driver_path is None:
            raise RuntimeError("Chromedriver not found in docker environment. Set IN_DOCKER=false to use webdriver_manager.")
        service = Service(executable_path=driver_path)
    else:
        # Prefer Selenium Manager (no explicit Service) to auto-manage driver and Chrome for Testing
        try:
            return webdriver.Chrome(options=chrome_options)
        except Exception:
            # Fallback to webdriver_manager to fetch a matching chromedriver
            try:
                from webdriver_manager.chrome import ChromeDriverManager
                service = Service(ChromeDriverManager().install())
                return webdriver.Chrome(service=service, options=chrome_options)
            except Exception as exc:
                raise RuntimeError(
                    "Не удалось запустить браузер. Установите Chrome/Chromium или используйте Selenium Manager/ webdriver-manager."
                ) from exc

    return webdriver.Chrome(service=service, options=chrome_options)


def format_phone(phone_str: str) -> str:
    return re.sub(r"\D", "", phone_str) if phone_str else ""


def sanitize_filename(name: str) -> str:
    return re.sub(r"[^a-zA-Z0-9._-]", "_", name)


def take_screenshot(driver: webdriver.Chrome, url: str, device_type: str, out_dir: str) -> str:
    os.makedirs(out_dir, exist_ok=True)
    parsed = urlparse(url)
    domain = parsed.netloc or sanitize_filename(url)
    ts = int(time.time())
    file_path = os.path.join(out_dir, f"{sanitize_filename(domain)}_{device_type}_{ts}.png")
    driver.save_screenshot(file_path)
    return file_path


def extract_phones(driver: webdriver.Chrome, phone_xpath: str) -> list[str]:
    elements = driver.find_elements(By.XPATH, phone_xpath)
    phones: list[str] = []
    for element in elements:
        # Prefer visible text
        text_value = (element.text or "").strip()
        href_value = (element.get_attribute("href") or "").strip()

        candidates = []
        if text_value:
            candidates.append(text_value)
        if href_value.startswith("tel:"):
            candidates.append(href_value.replace("tel:", ""))

        for c in candidates:
            normalized = format_phone(c)
            if normalized and normalized not in phones:
                phones.append(normalized)

        if len(phones) >= 3:  # Hard cap to keep it small
            break
    return phones


def get_phones_for_url(url: str, device_type: str, headless: bool, screenshot_dir: str | None = None) -> tuple[list[str], str | None]:
    driver = None
    screenshot_path = None
    try:
        driver = init_driver(device_type, headless=headless)
        driver.get(url)
        # Let dynamic content load
        time.sleep(3)

        # Try to wait for at least one phone link, but don't fail if absent
        phone_xpath = DEVICES[device_type]["xpaths"]["phone"]
        try:
            WebDriverWait(driver, 5).until(EC.presence_of_element_located((By.XPATH, phone_xpath)))
        except Exception:
            pass

        phones = extract_phones(driver, phone_xpath)

        if screenshot_dir:
            per_device_dir = os.path.join(screenshot_dir, device_type)
            screenshot_path = take_screenshot(driver, url, device_type, per_device_dir)

        return phones, screenshot_path

    except Exception as e:
        logger.error(f"Ошибка при обработке {url} ({device_type}): {str(e)}")
        return [], screenshot_path
    finally:
        if driver:
            driver.quit()


def read_urls(input_arg: str | None, input_file: str | None) -> list[str]:
    urls: list[str] = []
    if input_arg:
        urls.extend([u.strip() for u in input_arg.split(",") if u.strip()])
    if input_file and os.path.exists(input_file):
        with open(input_file, "r", encoding="utf-8") as f:
            for line in f:
                ln = line.strip()
                if ln:
                    urls.append(ln)
    # Deduplicate preserving order
    seen = set()
    ordered: list[str] = []
    for u in urls:
        if u not in seen:
            seen.add(u)
            ordered.append(u)
    return ordered


def main():
    parser = argparse.ArgumentParser(description="Парсер для поиска номеров телефона на страницах (desktop/mobile) со скриншотом и CSV выводом.")
    parser.add_argument("--urls", type=str, default="", help="Список URL через запятую.")
    parser.add_argument("--input-file", type=str, default="/workspace/input_urls.txt", help="Путь к файлу со списком URL (по одному в строке).")
    parser.add_argument("--output-dir", type=str, default="/workspace/output", help="Каталог для сохранения CSV и скриншотов.")
    parser.add_argument("--headless", action="store_true", help="Запуск браузера в headless режиме (по умолчанию вкл).")
    parser.add_argument("--no-headless", dest="headless", action="store_false", help="Отключить headless режим.")
    parser.set_defaults(headless=True)

    args = parser.parse_args()

    urls = read_urls(args.urls, args.input_file)
    if not urls:
        logger.error("Не заданы URL. Укажите --urls или --input-file с двумя URL.")
        return

    # Ограничим до двух URL, как указано в задаче
    if len(urls) > 2:
        logger.info(f"Передано {len(urls)} URL. Будут обработаны только первые два.")
        urls = urls[:2]

    os.makedirs(args.output_dir, exist_ok=True)
    screenshots_root = os.path.join(args.output_dir, "screenshots")
    os.makedirs(screenshots_root, exist_ok=True)

    csv_path = os.path.join(args.output_dir, "phones.csv")

    results_rows: list[list[str]] = []

    for url in urls:
        logger.info(f"Обработка URL: {url}")

        desktop_phones, desktop_shot = get_phones_for_url(
            url, "desktop", headless=args.headless, screenshot_dir=screenshots_root
        )
        # Берем до двух номеров
        desktop_phone1 = desktop_phones[0] if len(desktop_phones) >= 1 else ""
        desktop_phone2 = desktop_phones[1] if len(desktop_phones) >= 2 else ""

        mobile_phones, mobile_shot = get_phones_for_url(
            url, "mobile", headless=args.headless, screenshot_dir=screenshots_root
        )
        # Берем один основной номер с мобильной версии
        mobile_phone = mobile_phones[0] if len(mobile_phones) >= 1 else ""

        results_rows.append([url, desktop_phone1, desktop_phone2, mobile_phone])

        logger.info(
            f"URL обработан. Desktop: {desktop_phone1}, {desktop_phone2}; Mobile: {mobile_phone}."
        )
        if desktop_shot:
            logger.info(f"Скриншот desktop: {desktop_shot}")
        if mobile_shot:
            logger.info(f"Скриншот mobile: {mobile_shot}")

    # Запись CSV с нужными полями: url; номер телефона №1; номер телефона №2; номер телефона мобильный
    with open(csv_path, "w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f, delimiter=";")
        writer.writerow(["url", "номер телефона №1", "номер телефона №2", "номер телефона мобильный"])
        for row in results_rows:
            writer.writerow(row)

    logger.info(f"CSV сохранен: {csv_path}")


if __name__ == "__main__":
    main()