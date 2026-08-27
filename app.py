from flask import Flask, jsonify, request, render_template, session, redirect, url_for
from urllib.parse import urlparse, urljoin
from functools import wraps
import json
import csv
import os
import urllib.request
import uuid
from datetime import datetime, timedelta, timezone
from werkzeug.utils import secure_filename

# app.py はプロジェクト直下に置く。
# 実体（templates / static / data）は bousai_app/ 配下にあるので、そこを参照する。
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
APP_DIR = os.path.join(BASE_DIR, 'bousai_app')

app = Flask(
    __name__,
    template_folder=os.path.join(APP_DIR, 'templates'),
    static_folder=os.path.join(APP_DIR, 'static'),
)
app.secret_key = 'your-secret-key-here'
app.config['MAX_CONTENT_LENGTH'] = 12 * 1024 * 1024

# 管理者認証情報
ADMIN_CREDENTIALS = {
    'admin': '111',
    'resident': '000'
}

# ────────────────────────────────
# 気象警報・注意報設定
PREFECTURE_CODE = "020000"  # 青森県
AREA_NAME = "青森市"
# 気象庁の class20Items で使われる青森市の市区町村コード
AREA_CODE = "0220100"

WARNING_URL = (
    f"https://www.jma.go.jp/bosai/warning/data/r8/{PREFECTURE_CODE}.json"
)

JST = timezone(timedelta(hours=9))

# 警報・注意報のコード一覧
WARNING_CODES = {
    "00": "解除",
    "02": "暴風雪警報",
    "03": "レベル3大雨警報",
    "04": "洪水警報",
    "05": "暴風警報",
    "06": "大雪警報",
    "07": "波浪警報",
    "08": "レベル3高潮警報",
    "09": "レベル3土砂災害警報",
    "10": "レベル2大雨注意報",
    "12": "大雪注意報",
    "13": "風雪注意報",
    "14": "雷注意報",
    "15": "強風注意報",
    "16": "波浪注意報",
    "17": "融雪注意報",
    "18": "洪水注意報",
    "19": "レベル2高潮注意報",
    "20": "濃霧注意報",
    "21": "乾燥注意報",
    "22": "なだれ注意報",
    "23": "低温注意報",
    "24": "霜注意報",
    "25": "着氷注意報",
    "26": "着雪注意報",
    "27": "その他の注意報",
    "29": "レベル2土砂災害注意報",
    "32": "暴風雪特別警報",
    "33": "レベル5大雨特別警報",
    "35": "暴風特別警報",
    "36": "大雪特別警報",
    "37": "波浪特別警報",
    "38": "レベル5高潮特別警報",
    "39": "レベル5土砂災害特別警報",
    "43": "レベル4大雨危険警報",
    "48": "レベル4高潮危険警報",
    "49": "レベル4土砂災害危険警報"
}

# ────────────────────────────────
# サンプルデータの読み込み
DATA_FILE = os.path.join(APP_DIR, 'data', 'shelters.json')
SHELTER_CSV_FILE = os.path.join(BASE_DIR, '070801hinanbashoitiran.csv.csv')
INSTRUCTIONS_FILE = os.path.join(APP_DIR, 'data', 'instructions.json')
REPORTS_FILE = os.path.join(APP_DIR, 'data', 'reports.json')
UPLOAD_DIR = os.path.join(APP_DIR, 'static', 'uploads')
ALLOWED_PHOTO_EXTENSIONS = {'jpg', 'jpeg', 'png', 'gif', 'webp'}
ALLOWED_AMENITIES = {'ペット連れ込み可能', 'ベビー用品あり'}
ALLOWED_DISASTER_TYPES = {'津波', '河川氾濫', '道路冠水', '土砂崩れ', '積雪', '獣害'}
CSV_DISASTER_TYPES = ('洪水', '土砂災害', '高潮', '地震', '津波', '大規模な火事', '内水氾濫', '火山現象')

def load_json(path, default):
    """JSONファイルを読み込む（存在しない・壊れている場合は default を返す）"""
    try:
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return default

def load_shelters():
    """添付CSVをアプリ用の最小スキーマへ変換して読み込む"""
    try:
        with open(SHELTER_CSV_FILE, encoding='utf-8-sig', newline='') as file:
            return [{
                'id': int(row['№']),
                'name': row['施設名称'].strip(),
                'address': row['所在地'].strip(),
                'lat': float(row['緯度']),
                'lng': float(row['経度']),
                'type': '指定避難所' if row['指定避難所の適否'] in ('○', '▲', '福祉') else '指定緊急避難場所',
                'status': '状況未登録',
                'district': row['学区'].strip(),
                'unlock': row['解錠'].strip(),
                'designated_shelter': row['指定避難所の適否'].strip(),
                'disasters': {name: row[f'{name}の際の指定緊急避難場所の適否'].strip() for name in CSV_DISASTER_TYPES}
            } for row in csv.DictReader(file)]
    except (FileNotFoundError, KeyError, ValueError):
        return load_json(DATA_FILE, [])

shelters = load_shelters()
SHELTER_DISTRICTS = sorted({shelter.get('district', '') for shelter in shelters if shelter.get('district')})
instructions = load_json(INSTRUCTIONS_FILE, [])
reports = load_json(REPORTS_FILE, [])

def save_instructions():
    """指示ボードのデータをファイルに保存する"""
    try:
        with open(INSTRUCTIONS_FILE, 'w', encoding='utf-8') as f:
            json.dump(instructions, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


def save_shelters():
    """避難所データをファイルに保存する"""
    with open(DATA_FILE, 'w', encoding='utf-8') as f:
        json.dump(shelters, f, ensure_ascii=False, indent=2)

def save_reports():
    with open(REPORTS_FILE, 'w', encoding='utf-8') as file:
        json.dump(reports, file, ensure_ascii=False, indent=2)
# ────────────────────────────────

# ────────────────────────────────
# 認証関連の設定とヘルパー関数
def is_safe_url(target):
    """リダイレクト先URLが安全かどうかチェック"""
    ref_url = urlparse(request.host_url)
    test_url = urlparse(urljoin(request.host_url, target))
    return test_url.scheme in ('http', 'https') and ref_url.netloc == test_url.netloc

def login_required(f):
    """認証が必要なページに付けるデコレータ"""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not session.get('logged_in'):
            # 現在のURLをnextパラメータとしてログイン画面にリダイレクト
            return redirect(url_for('login', next=request.url))
        if session.get('role') != 'admin':
            return redirect(url_for('index'))
        return f(*args, **kwargs)
    return decorated_function

def get_japan_time():
    """日本時間（JST）の現在時刻を取得する"""
    return datetime.now(JST).strftime("%Y年%m月%d日 %H:%M")


def format_report_time(iso_str):
    """気象庁の発表時刻（ISO形式）をJSTの表示用文字列に変換する"""
    if not iso_str:
        return "不明"
    try:
        parsed = datetime.fromisoformat(iso_str.replace('Z', '+00:00'))
        if parsed.tzinfo:
            parsed = parsed.astimezone(JST)
        return parsed.strftime("%Y年%m月%d日 %H:%M")
    except ValueError:
        return iso_str


def filter_shelters(district=None):
    """district 指定があれば一致する避難所のみ、なければ全件を返す"""
    return [s for s in shelters if not district or s.get('district') == district]


def parse_area_warnings(warning_data):
    """気象庁の新形式JSONから対象市区町村の発表・継続中の情報を抽出する"""
    if not isinstance(warning_data, list):
        raise ValueError("気象庁の警報・注意報データが新形式の配列ではありません")

    warnings = []
    seen_codes = set()
    report_datetimes = []
    area_found = False

    for report in warning_data:
        if not isinstance(report, dict):
            continue

        report_datetime = report.get("reportDatetime")
        if isinstance(report_datetime, str) and report_datetime:
            report_datetimes.append(report_datetime)

        warning = report.get("warning")
        if not isinstance(warning, dict):
            continue

        class20_items = warning.get("class20Items", [])
        if not isinstance(class20_items, list):
            continue

        area = next(
            (
                item for item in class20_items
                if isinstance(item, dict)
                and item.get("areaCode") == AREA_CODE
            ),
            None
        )
        if not area:
            continue
        area_found = True

        kinds = area.get("kinds", [])
        if not isinstance(kinds, list):
            continue

        for kind in kinds:
            if not isinstance(kind, dict):
                continue

            status = kind.get("status", "")
            code = kind.get("code", "")
            if status not in ("発表", "継続") or not code or code in seen_codes:
                continue

            warnings.append({
                "name": WARNING_CODES.get(
                    code,
                    f"不明な警報・注意報 (コード: {code})"
                ),
                "code": code,
                "status": status
            })
            seen_codes.add(code)

    if not area_found:
        raise ValueError(
            f"気象庁データに{AREA_NAME}（地域コード: {AREA_CODE}）が見つかりません"
        )

    latest_report_datetime = max(report_datetimes, default="")
    return warnings, latest_report_datetime


def get_weather_warnings():
    """対象市区町村の警報・注意報を取得する"""
    try:
        # 青森県の新形式（令和8年～）警報・注意報データを取得
        request = urllib.request.Request(
            WARNING_URL,
            headers={"User-Agent": "bousai-app/1.0"}
        )
        with urllib.request.urlopen(request, timeout=10) as res:
            warning_data = json.loads(res.read())

        warnings, report_datetime = parse_area_warnings(warning_data)

        return {
            "area_name": AREA_NAME,
            "warnings": warnings,
            "report_time": format_report_time(report_datetime),
            "last_fetch_time": get_japan_time()
        }

    except Exception as error:
        return {
            "area_name": AREA_NAME,
            "warnings": [],
            "report_time": "取得失敗",
            "last_fetch_time": get_japan_time(),
            "error": True,
            "error_message": str(error)
        }


# トップページ：templates/index.html を返す（住民向け指示も表示する）
@app.route('/')
def index():
    resident_notices = [i for i in instructions if i.get('target') == '住民']
    return render_template('index.html', resident_notices=resident_notices, shelters=shelters)

# ログインページ
@app.route('/login', methods=['GET', 'POST'])
def login():
    # リダイレクト先を取得（通常はホーム画面）
    next_url = request.args.get('next') or request.form.get('next')

    # 安全でないURLの場合はデフォルトページにリダイレクト
    if not next_url or not is_safe_url(next_url):
        next_url = url_for('index')

    if request.method == 'POST':
        password = request.form.get('password', '').strip()

        # 認証チェック
        username = next(
            (name for name, registered_password in ADMIN_CREDENTIALS.items()
             if registered_password == password),
            None
        )
        if username:
            session['logged_in'] = True
            session['username'] = username
            session['role'] = 'admin' if username == 'admin' else 'resident'
            # ログイン成功後は指定されたページにリダイレクト
            return redirect(next_url)
        return render_template('login.html', error=True, message="パスワードが正しくありません。", next=next_url)

    # ログイン済みの場合は指定されたページにリダイレクト
    if session.get('logged_in'):
        return redirect(next_url)

    return render_template('login.html', next=next_url)

# ログアウト
@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('index'))

# 避難所登録ページ
@app.route('/shelter_register', methods=['GET', 'POST'])
@login_required
def shelter_register():
    if request.method == 'POST':
        name = request.form.get('name', '').strip()
        postal_code = request.form.get('postal_code', '').strip()
        address = request.form.get('address', '').strip()
        capacity = request.form.get('capacity', '').strip()
        comment = request.form.get('comment', '').strip()
        amenities = [value for value in request.form.getlist('amenities') if value in ALLOWED_AMENITIES]
        disaster_types = [value for value in request.form.getlist('disaster_types') if value in ALLOWED_DISASTER_TYPES]
        district = request.form.get('district', '').strip()
        unlock = request.form.get('unlock', '').strip()
        designated_shelter = request.form.get('designated_shelter', '').strip()
        supported_disasters = [value for value in request.form.getlist('supported_disasters') if value in CSV_DISASTER_TYPES]
        latitude = request.form.get('latitude', '').strip()
        longitude = request.form.get('longitude', '').strip()
        photo = request.files.get('photo')
        form_data = {
            'name': name, 'postal_code': postal_code, 'address': address,
            'capacity': capacity, 'comment': comment, 'amenities': amenities,
            'disaster_types': disaster_types, 'latitude': latitude,
            'longitude': longitude, 'district': district, 'unlock': unlock,
            'designated_shelter': designated_shelter, 'supported_disasters': supported_disasters
        }
        normalized_postal_code = postal_code.replace('-', '')
        if not name or not postal_code or not address or not capacity:
            return render_template(
                'shelter_register.html',
                error=True, message='避難所名、郵便番号、住所、収容人数は必須です。',
                form_data=form_data
            ), 400
        if any(shelter.get('name', '').strip() == name for shelter in shelters):
            return render_template(
                'shelter_register.html', error=True,
                message='同名の避難所は登録できません。', form_data=form_data
            ), 400
        if len(normalized_postal_code) != 7 or not normalized_postal_code.isdigit():
            return render_template(
                'shelter_register.html', error=True,
                message='郵便番号は7桁で入力してください。', form_data=form_data
            ), 400
        try:
            capacity_value = int(capacity)
        except ValueError:
            return render_template(
                'shelter_register.html', error=True,
                message='収容人数は1以上の整数で入力してください。', form_data=form_data
            ), 400
        if capacity_value < 1:
            return render_template(
                'shelter_register.html', error=True,
                message='収容人数は1以上の整数で入力してください。',
                form_data=form_data
            ), 400
        coordinates = {}
        if latitude or longitude:
            try:
                latitude_value = float(latitude)
                longitude_value = float(longitude)
                if not -90 <= latitude_value <= 90 or not -180 <= longitude_value <= 180:
                    raise ValueError
                coordinates = {'latitude': latitude_value, 'longitude': longitude_value, 'lat': latitude_value, 'lng': longitude_value}
            except ValueError:
                return render_template('shelter_register.html', error=True, message='緯度と経度は両方とも正しい範囲の数値で入力してください。', form_data=form_data), 400
        photo_path = None
        if photo and photo.filename:
            safe_name = secure_filename(photo.filename)
            extension = safe_name.rsplit('.', 1)[-1].lower() if '.' in safe_name else ''
            if extension not in ALLOWED_PHOTO_EXTENSIONS:
                return render_template('shelter_register.html', error=True, message='写真形式はJPG、JPEG、PNG、GIF、WEBPのみ対応しています。', form_data=form_data), 400
            photo.stream.seek(0, os.SEEK_END)
            photo_size = photo.stream.tell()
            photo.stream.seek(0)
            if photo_size > 10 * 1024 * 1024:
                return render_template('shelter_register.html', error=True, message='写真は10MB以内にしてください。', form_data=form_data), 400

        next_id = max((shelter.get('id', 0) for shelter in shelters), default=0) + 1
        shelters.append({
            'id': next_id, 'name': name, 'postal_code': normalized_postal_code,
            'address': address, 'capacity': capacity_value, 'comment': comment,
            'amenities': amenities, 'disaster_types': disaster_types,
            'district': district, 'unlock': unlock,
            'designated_shelter': designated_shelter,
            'supported_disasters': supported_disasters,
            **coordinates
        })
        try:
            if photo and photo.filename:
                os.makedirs(UPLOAD_DIR, exist_ok=True)
                stored_name = f'{uuid.uuid4().hex}.{extension}'
                photo.save(os.path.join(UPLOAD_DIR, stored_name))
                photo_path = f'uploads/{stored_name}'
                shelters[-1]['photo'] = photo_path
            save_shelters()
        except OSError:
            if photo_path:
                try:
                    os.remove(os.path.join(APP_DIR, 'static', photo_path))
                except OSError:
                    pass
            shelters.pop()
            return render_template(
                'shelter_register.html',
                error=True,
                message='避難所情報を保存できませんでした。', form_data=form_data
            ), 500

        return render_template(
            'shelter_register.html',
            success=True,
            message='避難所を登録しました。', form_data={}
        )

    return render_template('shelter_register.html', form_data={}, districts=SHELTER_DISTRICTS)

# 避難所検索ページ
@app.route('/shelter_search')
def shelter_search():
    return render_template('shelter_search.html', shelters=shelters, districts=SHELTER_DISTRICTS, disaster_types=CSV_DISASTER_TYPES)

@app.route('/report', methods=['GET', 'POST'])
def report():
    if request.method == 'POST':
        report_type = request.form.get('report_type', '').strip()
        location = request.form.get('location', '').strip()
        detail = request.form.get('detail', '').strip()
        allowed_types = {'火災', '浸水・洪水', '土砂災害', '道路の危険', 'けが人・救助', 'その他'}
        allowed_locations = {'自宅付近', '避難所付近', '道路・交差点', '場所がわからない'}
        if report_type not in allowed_types or location not in allowed_locations:
            return render_template('report.html', error='項目を選択してください。'), 400
        reports.append({
            'id': len(reports) + 1,
            'report_type': report_type,
            'location': location,
            'detail': detail,
            'created_at': get_japan_time()
        })
        save_reports()
        return render_template('report.html', success=True)
    return render_template('report.html')

# 全施設一覧ページ
@app.route('/all_shelters')
def all_shelters():
    return render_template('search_results.html', results=shelters)


# 指示ボード：住民向けの指示を一覧で確認する
@app.route('/board')
@login_required
def board():
    resident_instructions = [i for i in instructions if i.get('target') == '住民']
    return render_template('board.html', instructions=resident_instructions)

# 検索結果ページ：templates/search_results.html を返す
@app.route('/search_results')
def search_results():
    results = filter_shelters(request.args.get('district'))
    return render_template('search_results.html', results=results)

# JSON API：/shelters?district=地区名
@app.route('/shelters', methods=['GET'])
def get_shelters():
    results = filter_shelters(request.args.get('district'))

    if not results:
        # 見つからなければエラー JSON を返す
        return jsonify({'error': 'No shelters found'}), 404

    # 見つかったらリストを JSON で返す
    return jsonify(results)

# 気象警報・注意報API
@app.route('/api/weather_warnings')
def api_weather_warnings():
    """気象警報・注意報をJSON形式で返すAPI"""
    return jsonify(get_weather_warnings())

if __name__ == '__main__':
    app.run(debug=True, port=5000)
