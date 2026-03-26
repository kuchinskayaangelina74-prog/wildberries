import json
from concurrent.futures import ThreadPoolExecutor, as_completed
import requests
import pandas as pd


query = "пальто из натуральной шерсти"
full_file = "full_catalog.xlsx"
filtered_file = "filtered_catalog.xlsx"

search_url = "https://search.wb.ru/exactmatch/ru/common/v4/search"
detail_url = "https://wbx-content-v2.wbstatic.net/ru/{}.json"

UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/125.0 Safari/537.36"
)

def extract_products(data: dict) -> list[dict]:
    if not data:
        return []

    products = data.get("products")
    if isinstance(products, list) and products:
        return products

    data_products = data.get("data", {}).get("products")
    if isinstance(data_products, list) and data_products:
        return data_products

    sr = data.get("search_result", {})
    if isinstance(sr, dict):
        sr_products = sr.get("products")
        if isinstance(sr_products, list) and sr_products:
            return sr_products

        sr_items = sr.get("items")
        if isinstance(sr_items, list) and sr_items:
            return sr_items

    return []


def fetch_page(page: int) -> dict:
    params = {
        "query": query,
        "page": page,
        "appType": 1,
        "curr": "rub",
        "dest": -1257786,
        "lang": "ru",
        "resultset": "catalog",
        "sort": "popular",
        "spp": 30,
        "hide_dtype": 13,
        "limit": 100,
    }

    headers = {"User-Agent": UA, "Accept": "application/json, text/plain, */*"}
    try:
        r = requests.get(search_url, params=params, headers=headers, timeout=15)
        if r.status_code == 200:
            return r.json()

    except Exception:
        return {}

    return {}


def get_detail(nm_id: int) -> dict:
    headers = {"User-Agent": UA, "Accept": "application/json"}
    r = requests.get(detail_url.format(nm_id), headers=headers, timeout=15)
    if r.status_code == 200:
        return r.json()

    return {}


def get_sizes_and_stock(card: dict) -> tuple[str, int]:
    sizes = []
    stock_sum = 0
    for s in card.get("sizes", []):
        if s.get("name"):
            sizes.append(str(s["name"]))

        for st in s.get("stocks", []):
            stock_sum += int(st.get("qty", 0) or 0)
    return ", ".join(sorted(set(sizes))), stock_sum


def get_images(nm_id: int, count: int) -> str:
    if not isinstance(count, int) or count <= 0:
        count = 1
    return ", ".join(
        f"https://images.wbstatic.net/c516x688/new/{nm_id}-{i}.jpg"
        for i in range(1, count + 1)
    )


def get_country(card: dict, detail: dict) -> str:
    val = detail.get("countryProduction")
    if isinstance(val, list) and val:
        return ", ".join([str(x) for x in val if x])

    if isinstance(val, str) and val.strip():
        return val.strip()

    for key in ["country", "productionCountry", "madeIn", "country_origin", "countryName"]:
        v = detail.get(key)
        if isinstance(v, str) and v.strip():
            return v.strip()

        if isinstance(v, list) and v:
            return ", ".join([str(x) for x in v if x])

    for key in ["countryProduction", "country", "productionCountry", "madeIn", "countryName", "country_origin"]:
        v = card.get(key)
        if isinstance(v, str) and v.strip():
            return v.strip()

        if isinstance(v, list) and v:
            return ", ".join([str(x) for x in v if x])

    for opt in (detail.get("options") or []):
        if not isinstance(opt, dict):
            continue

        name = str(opt.get("name", "")).lower()
        if "страна" in name:
            v = opt.get("value")
            if isinstance(v, list):
                txt = ", ".join([str(x) for x in v if x])

                if txt:
                    return txt

            if isinstance(v, str) and v.strip():
                return v.strip()

            if v:
                return str(v)

    for ch in (detail.get("characteristics") or []):
        if not isinstance(ch, dict):
            continue

        name = str(ch.get("name", "")).lower()
        if "страна" in name:
            v = ch.get("value")
            if isinstance(v, list):
                txt = ", ".join([str(x) for x in v if x])
                if txt:
                    return txt

            if isinstance(v, str) and v.strip():
                return v.strip()
                
            if v:
                return str(v)

    return "Не указано"


def chunked(items, size):
    if size <= 0:
        return [items]

    return [items[i : i + size] for i in range(0, len(items), size)]


def fetch_details_baskets(nm_ids: list[int], basket_size: int = 25, workers: int = 8) -> dict[int, dict]:
    details_by_id: dict[int, dict] = {}
    baskets = chunked(nm_ids, basket_size)

    for basket in baskets:
        if not basket:
            continue

        with ThreadPoolExecutor(max_workers=workers) as ex:
            futures = {ex.submit(get_detail, nm_id): nm_id for nm_id in basket}
            for fut in as_completed(futures):
                nm_id = futures[fut]
                try:
                    details_by_id[nm_id] = fut.result() or {}
                except Exception:
                    details_by_id[nm_id] = {}
    return details_by_id


def collect_products() -> list[dict]:
    result = []
    page = 1

    while True:
        print(f"Сбор страницы {page}")
        data = fetch_page(page)
        products = extract_products(data)

        if page == 1 and not products:
            for _ in range(2):
                data = fetch_page(page)
                products = extract_products(data)
                if products:
                    break

        if not products:
            break

        nm_ids = []
        for card in products:
            nm_id = card.get("nmId") or card.get("id")
            if nm_id:
                nm_ids.append(int(nm_id))
        details_by_id = fetch_details_baskets(nm_ids, basket_size=20, workers=8)

        for card in products:
            nm_id = card.get("nmId") or card.get("id")
            if not nm_id:
                continue
            
            nm_id = int(nm_id)

            detail = details_by_id.get(nm_id, {}) or {}
            sizes, stock = get_sizes_and_stock(card)

            price_u = (
                card.get("salePriceU") 
                or card.get("priceU") 
                or card.get("salePrice") 
                or 0 
            )

            rating = float(card.get("reviewRating") or card.get("rating") or 0)
            feedbacks = int(card.get("feedbacks") or card.get("feedbackCount") or 0)
            pics = int(card.get("pics") or card.get("picsCount") or 1)
            seller_id = card.get("supplierId")

            options = (
                detail.get("options")
                or detail.get("characteristics")
                or card.get("options")
                or card.get("characteristics")
                or []
            )

            result.append(
                {
                    "Ссылка на товар": f"https://www.wildberries.ru/catalog/{nm_id}/detail.aspx",
                    "Артикул": nm_id,
                    "Название": card.get("name", ""),
                    "Цена": round(float(price_u) / 100, 2),
                    "Описание": detail.get("description") or card.get("description", ""),
                    "Ссылки на изображения": get_images(nm_id, pics),
                    "Характеристики": json.dumps(
                        options, ensure_ascii=False
                    ),
                    "Название селлера": card.get("supplier", ""),
                    "Ссылка на селлера": (
                        f"https://www.wildberries.ru/seller/{seller_id}"
                        if seller_id
                        else ""
                    ),
                    "Размеры товара": sizes,
                    "Остатки по товару": stock,
                    "Рейтинг": rating,
                    "Количество отзывов": feedbacks,
                    "Страна производства": get_country(card, detail),
                }
            )

        page += 1
    return result


def main() -> None:
    rows = collect_products()
    if not rows:
        print("Нет данных для сохранения")
        return

    df = pd.DataFrame(rows)
    df["Страна производства"] = df["Страна производства"].fillna("Не указано")

    required_cols = [
        "Ссылка на товар",
        "Артикул",
        "Название",
        "Цена",
        "Описание",
        "Ссылки на изображения",
        "Характеристики",
        "Название селлера",
        "Ссылка на селлера",
        "Размеры товара",
        "Остатки по товару",
        "Рейтинг",
        "Количество отзывов",
    ]

    df_required = df[required_cols]

    df_required.to_excel(full_file, index=False)

    df2 = df[
        (df["Рейтинг"] >= 4.5)
        & (df["Цена"] <= 10000)
        & (df["Страна производства"].str.contains("Россия", case=False, na=False))
    ]
    df2_required = df2[required_cols]
    df2_required.to_excel(filtered_file, index=False)

    print(f"Сохранено: {full_file} ({len(df)} строк)")
    print(f"Сохранено: {filtered_file} ({len(df2)} строк)")


if __name__ == "__main__":
    main()


 