# Парсер телефонных номеров (desktop/mobile) с скриншотами

Скрипт ищет телефонные номера на двух заданных URL в двух разрешениях (desktop и mobile), делает скриншоты и сохраняет результаты в CSV.

## Требования
- Python 3.10+
- Google Chrome/Chromium и соответствующий chromedriver, либо `webdriver-manager`

Установка зависимостей:

```bash
pip install -r requirements.txt
```

Если вы запускаете в контейнере/CI, где есть системные `chromium` и `chromedriver`, установите переменную окружения:

```bash
export IN_DOCKER=true
```

В противном случае будет использован `webdriver-manager` для загрузки совместимого chromedriver.

## Подготовка URL
Укажите два URL в файле `input_urls.txt` (по одному в строке), либо передайте через флаг `--urls`.

Пример файла `input_urls.txt`:
```
https://site1.example
https://site2.example
```

## Запуск

```bash
python phone_parser.py --input-file /workspace/input_urls.txt --headless
```
или
```bash
python phone_parser.py --urls "https://site1.example,https://site2.example" --headless
```

Результаты:
- CSV: `/workspace/output/phones.csv` с заголовками `url; номер телефона №1; номер телефона №2; номер телефона мобильный`
- Скриншоты: `/workspace/output/screenshots/desktop/*.png` и `/workspace/output/screenshots/mobile/*.png`

## Примечания
- Номера ищутся по ссылкам `<a href="tel:">`. Если текст ссылки пустой, скрипт берёт номер из `href`.
- На desktop берутся максимум два номера, на mobile — один.