import streamlit as st
from openai import OpenAI
import requests
import uuid
import urllib3
import httpx
import json
import re
import base64
from PIL import Image
import io
from datetime import datetime, date, timedelta

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

st.set_page_config(page_title="AI-Диетолог", layout="wide", page_icon="🥗")

# --- КРАСИВЫЙ ДИЗАЙН (CSS) ---
st.markdown("""
<style>
    .stMetric {
        background-color: #f0f2f6;
        padding: 15px;
        border-radius: 10px;
        box-shadow: 0 4px 6px rgba(0,0,0,0.1);
    }
    .stButton>button {
        width: 100%;
        border-radius: 8px;
        font-weight: bold;
    }
    h1 { color: #2E7D32; }
</style>
""", unsafe_allow_html=True)

st.title("🥗 AI-Диетолог и Дневник Питания")

# --- ИНИЦИАЛИЗАЦИЯ ПАМЯТИ ---
if 'history' not in st.session_state:
    st.session_state['history'] = [] # Здесь храним всю съеденную еду
if 'profile' not in st.session_state:
    st.session_state['profile'] = None

# --- ПОДКЛЮЧЕНИЕ К GIGACHAT ---
@st.cache_resource(ttl=1500, show_spinner=False)
def get_gigachat_client():
    try:
        auth_key = st.secrets["GIGACHAT_AUTH_KEY"]
        auth_url = "https://ngw.devices.sberbank.ru:9443/api/v2/oauth"
        payload = 'scope=GIGACHAT_API_PERS'
        headers = {
            'Content-Type': 'application/x-www-form-urlencoded',
            'Accept': 'application/json',
            'RqUID': str(uuid.uuid4()),
            'Authorization': f'Basic {auth_key}'
        }
        token_response = requests.post(auth_url, headers=headers, data=payload, verify=False)
        access_token = token_response.json()['access_token']
        http_client = httpx.Client(verify=False)
        return OpenAI(api_key=access_token, base_url="https://api.giga.chat/v1", http_client=http_client)
    except Exception as e:
        st.error(f"Ошибка GigaChat: {e}")
        st.stop()

client = get_gigachat_client()

# --- РАСЧЕТ НОРМ (Формула Миффлина-Сан Жеора) ---
def calculate_norms(profile):
    w, h, a = profile['weight'], profile['height'], profile['age']
    if profile['gender'] == "Мужской":
        bmr = (10 * w) + (6.25 * h) - (5 * a) + 5
    else:
        bmr = (10 * w) + (6.25 * h) - (5 * a) - 161
    
    activity_multipliers = {
        "Сидячий (мало движений)": 1.2,
        "Легкая активность (1-3 дня/нед)": 1.375,
        "Средняя активность (3-5 дней/нед)": 1.55,
        "Высокая активность (6-7 дней/нед)": 1.725
    }
    tdee = bmr * activity_multipliers[profile['activity']]
    
    if profile['goal'] == "Похудеть":
        target_cal = tdee - 500
    elif profile['goal'] == "Набрать массу":
        target_cal = tdee + 500
    else:
        target_cal = tdee
        
    # Распределение БЖУ (25% белки, 30% жиры, 45% углеводы)
    protein = (target_cal * 0.25) / 4
    fat = (target_cal * 0.30) / 9
    carbs = (target_cal * 0.45) / 4
    
    return int(target_cal), int(protein), int(fat), int(carbs)

# --- БОКОВАЯ ПАНЕЛЬ: АНКЕТА ---
with st.sidebar:
    st.header("👤 Ваш профиль")
    with st.form("profile_form"):
        gender = st.radio("Пол", ["Мужской", "Женский"])
        age = st.number_input("Возраст", 10, 100, 30)
        weight = st.number_input("Вес (кг)", 30.0, 200.0, 70.0, step=0.5)
        height = st.number_input("Рост (см)", 100.0, 250.0, 175.0)
        activity = st.selectbox("Активность", [
            "Сидячий (мало движений)", 
            "Легкая активность (1-3 дня/нед)", 
            "Средняя активность (3-5 дней/нед)", 
            "Высокая активность (6-7 дней/нед)"
        ])
        goal = st.selectbox("Цель", ["Похудеть", "Поддерживать вес", "Набрать массу"])
        
        if st.form_submit_button("Рассчитать норму", type="primary"):
            st.session_state['profile'] = {
                "gender": gender, "age": age, "weight": weight, 
                "height": height, "activity": activity, "goal": goal
            }
            st.success("Профиль сохранен!")

# Если профиль не заполнен, показываем заглушку
if not st.session_state['profile']:
    st.info("👈 Пожалуйста, заполните ваш профиль в левой панели, чтобы рассчитать дневную норму калорий и БЖУ.")
    st.stop()

# Считаем нормы на основе профиля
target_cal, target_prot, target_fat, target_carb = calculate_norms(st.session_state['profile'])

# --- ОСНОВНОЙ ИНТЕРФЕЙС: ВКЛАДКИ ---
tab1, tab2 = st.tabs(["📸 Сканер еды", "📊 Дневник питания"])

# --- ВКЛАДКА 1: СКАНЕР ---
with tab1:
    st.subheader("Сфотографируйте блюдо или загрузите фото")
    
    img_file = st.camera_input("Сделать фото")
    if not img_file:
        img_file = st.file_uploader("Или загрузите изображение", type=["jpg", "jpeg", "png"])
        
    if img_file is not None:
        # Подготовка картинки
        image = Image.open(img_file)
        image = image.convert('RGB')
        buffered = io.BytesIO()
        image.save(buffered, format="JPEG")
        base64_image = base64.b64encode(buffered.getvalue()).decode('utf-8')
        
        st.image(image, caption="Ваше блюдо", width=300)
        
        if st.button("🔍 Проанализировать блюдо", type="primary"):
            with st.spinner("AI-Диетолог изучает фото..."):
                system_prompt = """
                Ты — профессиональный нутрициолог. Посмотри на фото еды. Определи блюдо и посчитай его БЖУ и калорийность на 100 грамм.
                Также оцени общий вес порции на фото (в граммах).
                Верни ответ СТРОГО в JSON формате:
                {
                  "dish_name": "Название блюда",
                  "total_weight_g": 250,
                  "calories_100g": 150,
                  "protein_100g": 10.5,
                  "fat_100g": 5.2,
                  "carbs_100g": 20.1
                }
                """
                try:
                    response = client.chat.completions.create(
                        model="GigaChat-2-Max",", # Для фото нужна Pro или Max
                        messages=[
                            {"role": "user", "content": [
                                {"type": "text", "text": system_prompt},
                                {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{base64_image}"}}
                            ]}
                        ],
                        temperature=0.1
                    )
                    answer = response.choices[0].message.content
                    clean_json = re.sub(r'```json\n?|\n?```', '', answer).strip()
                    food_data = json.loads(clean_json)
                    
                    # Пересчитываем БЖУ на общий вес порции
                    weight = food_data.get('total_weight_g', 100)
                    mult = weight / 100.0
                    
                    total_cal = int(food_data.get('calories_100g', 0) * mult)
                    total_prot = round(food_data.get('protein_100g', 0) * mult, 1)
                    total_fat = round(food_data.get('fat_100g', 0) * mult, 1)
                    total_carb = round(food_data.get('carbs_100g', 0) * mult, 1)
                    
                    st.success(f"Блюдо распознано: **{food_data['dish_name']}** (порция ~{weight} г)")
                    
                    # Красивые карточки
                    c1, c2, c3, c4 = st.columns(4)
                    c1.metric("Ккал", total_cal)
                    c2.metric("Белки", f"{total_prot} г")
                    c3.metric("Жиры", f"{total_fat} г")
                    c4.metric("Углеводы", f"{total_carb} г")
                    
                    # Кнопка добавления в дневник
                    if st.button("✅ Добавить в дневник", type="primary"):
                        st.session_state['history'].append({
                            "date": str(date.today()),
                            "name": food_data['dish_name'],
                            "cal": total_cal,
                            "prot": total_prot,
                            "fat": total_fat,
                            "carb": total_carb
                        })
                        st.toast("Добавлено в дневник!", icon="✅")
                        st.rerun() # Обновляем страницу, чтобы обновить статистику

                except Exception as e:
                    st.error(f"Ошибка распознавания: {e}")

# --- ВКЛАДКА 2: ДНЕВНИК И СТАТИСТИКА ---
with tab2:
    st.subheader("📊 Статистика за сегодня")
    
    today_str = str(date.today())
    # Фильтруем историю только за сегодня
    today_food = [item for item in st.session_state['history'] if item['date'] == today_str]
    
    # Считаем съеденное
    eaten_cal = sum(item['cal'] for item in today_food)
    eaten_prot = sum(item['prot'] for item in today_food)
    eaten_fat = sum(item['fat'] for item in today_food)
    eaten_carb = sum(item['carb'] for item in today_food)
    
    # Вывод прогресса
    col1, col2, col3, col4 = st.columns(4)
    
    def show_progress(col, label, eaten, target, unit=""):
        col.metric(f"{label}", f"{eaten} / {target} {unit}", f"Осталось: {max(0, target - eaten)}")
        progress = min(eaten / target, 1.0) if target > 0 else 0
        col.progress(progress)
        
    show_progress(col1, "Калории", eaten_cal, target_cal, "ккал")
    show_progress(col2, "Белки", eaten_prot, target_prot, "г")
    show_progress(col3, "Жиры", eaten_fat, target_fat, "г")
    show_progress(col4, "Углеводы", eaten_carb, target_carb, "г")
    
    st.divider()
    
    st.subheader("🍽 Что я съел сегодня:")
    if today_food:
        for i, item in enumerate(today_food):
            with st.expander(f"{item['name']} — {item['cal']} ккал"):
                st.write(f"Б: {item['prot']} г | Ж: {item['fat']} г | У: {item['carb']} г")
    else:
        st.info("Вы пока ничего не добавили. Сфотографируйте еду во вкладке «Сканер»!")
        
    # Кнопка очистки истории (на случай ошибок)
    if st.button("Очистить дневник"):
        st.session_state['history'] = []
        st.rerun()
