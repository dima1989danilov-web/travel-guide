import streamlit as st
from openai import OpenAI
import requests
import uuid
import urllib3
import httpx
import json
import re
import folium
from streamlit_folium import st_folium

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

st.set_page_config(page_title="ИИ-Гид", layout="wide", page_icon="🗺️")

st.title("🗺️ Умный туристический гид")
st.write("Введите город и ваши интересы, а я составлю маршрут и покажу его на карте!")

# --- Подключение к GigaChat ---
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

# --- Ввод данных пользователем ---
with st.form("route_form"):
    col1, col2 = st.columns(2)
    with col1:
        city = st.text_input("В каком городе планируете прогулку?", "Москва")
    with col2:
        interests = st.text_input("Ваши интересы?", "Архитектура, кофейни, парки")
    
    submit_btn = st.form_submit_button("Построить маршрут", type="primary")

# --- Логика генерации ---
if submit_btn:
    if not city:
        st.warning("Пожалуйста, введите город.")
    else:
        with st.spinner("ИИ прокладывает маршрут и ищет координаты..."):
            # Жесткий промпт, чтобы ИИ выдал строго JSON
            system_prompt = f"""
            Ты — профессиональный туристический гид. Составь логичный пеший маршрут по городу {city} на основе интересов: {interests}.
            Верни ответ СТРОГО в формате JSON (без лишнего текста, без markdown-разметки ```json).
            Формат:
            [
              {{"name": "Название места 1", "lat": 55.7558, "lon": 37.6173, "desc": "Краткое описание"}},
              {{"name": "Название места 2", "lat": 55.7601, "lon": 37.6185, "desc": "Краткое описание"}}
            ]
            Обязательно используй реальные координаты (широту и долготу) этих мест. Сделай 4-5 точек.
            """
            
            try:
                response = client.chat.completions.create(
                    model="GigaChat-2",
                    messages=[{"role": "user", "content": system_prompt}],
                    temperature=0.3
                )
                answer = response.choices[0].message.content
                
                # Очищаем ответ от возможных маркдаун-тегов, которые может добавить ИИ
                clean_json = re.sub(r'```json\n?|\n?```', '', answer).strip()
                
                # Парсим JSON
                places = json.loads(clean_json)
                
                if len(places) > 0:
                    # СОХРАНЯЕМ РЕЗУЛЬТАТ В ПАМЯТЬ, ЧТОБЫ КАРТА НЕ ИСЧЕЗАЛА
                    st.session_state['route_places'] = places
                    st.session_state['route_city'] = city
                else:
                    st.error("ИИ не смог найти места по вашему запросу. Попробуйте изменить интересы.")
                    if 'route_places' in st.session_state:
                        del st.session_state['route_places']
                    
            except json.JSONDecodeError:
                st.error("Ошибка формата: ИИ вернул данные не в том виде. Попробуйте еще раз.")
                st.write("Ответ ИИ:", answer) # Для отладки
            except Exception as e:
                st.error(f"Произошла ошибка: {e}")

# --- ОТРИСОВКА РЕЗУЛЬТАТОВ (ВНЕ БЛОКА НАЖАТИЯ КНОПКИ) ---
# Этот блок срабатывает, если в памяти есть сохраненный маршрут
if 'route_places' in st.session_state and st.session_state['route_places']:
    places = st.session_state['route_places']
    st.success(f"Маршрут по городу {st.session_state.get('route_city', '')} готов!")
    
    # Выводим список мест
    st.subheader("📍 Ваш маршрут:")
    for i, place in enumerate(places):
        st.write(f"**{i+1}. {place['name']}** — {place['desc']}")
    
    # Создаем карту (центр - первая точка)
    start_lat = places[0]['lat']
    start_lon = places[0]['lon']
    m = folium.Map(location=[start_lat, start_lon], zoom_start=13)
    
    # Добавляем точки на карту
    coordinates = []
    for i, place in enumerate(places):
        coordinates.append([place['lat'], place['lon']])
        
        # Красивая иконка
        folium.Marker(
            location=[place['lat'], place['lon']],
            popup=f"<b>{i+1}. {place['name']}</b><br>{place['desc']}",
            tooltip=place['name'],
            icon=folium.Icon(color='red', icon='info-sign')
        ).add_to(m)
    
    # Рисуем линии маршрута
    folium.PolyLine(coordinates, color="blue", weight=3, opacity=0.8).add_to(m)
    
    # Выводим карту в Streamlit (returned_objects=[] не дает карте перезапускать страницу)
    st_folium(m, width=800, height=500, returned_objects=[])
