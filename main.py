import streamlit as st
from openai import OpenAI
import requests
import uuid
import urllib3
import httpx
import json
import re
import folium
import folium.plugins as plugins
from streamlit_folium import st_folium
from statistics import mean
from geopy.geocoders import Nominatim
from geopy.exc import GeocoderTimedOut

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

st.set_page_config(page_title="ИИ-Гид", layout="wide", page_icon="🗺️")

st.title("🗺️ Умный туристический гид")
st.write("Введите город и ваши интересы, а я составлю маршрут и покажу его на карте!")

if 'city_input' not in st.session_state:
    st.session_state['city_input'] = "Москва"
if 'interests_input' not in st.session_state:
    st.session_state['interests_input'] = "Архитектура, кофейни, парки"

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
        city = st.text_input("В каком городе планируете прогулку?", key="city_input")
    with col2:
        interests = st.text_input("Ваши интересы?", key="interests_input")
    
    submit_btn = st.form_submit_button("Построить маршрут", type="primary")

# --- Логика генерации ---
if submit_btn:
    if not city:
        st.warning("Пожалуйста, введите город.")
    else:
        with st.spinner("Определяем координаты города и прокладываем маршрут..."):
            # 1. Определяем реальные координаты города через OpenStreetMap
            geolocator = Nominatim(user_agent="travel_guide_app")
            city_coords = None
            try:
                location = geolocator.geocode(city + ", Россия", timeout=10)
                if location:
                    city_coords = (location.latitude, location.longitude)
            except Exception:
                pass # Если не удалось найти, работаем по-старому

            # Если нашли координаты города, передаем их ИИ в промпт
            coords_prompt = ""
            if city_coords:
                coords_prompt = f"Центр города {city} находится по координатам {city_coords[0]}, {city_coords[1]}. Ищи места СТРОГО в радиусе 10 км от этой точки."

            system_prompt = f"""
            Ты — профессиональный туристический гид. Составь логичный пеший маршрут по городу {city} на основе интересов: {interests}.
            {coords_prompt}
            КАТЕГОРИЧЕСКИ ЗАПРЕЩЕНО использовать места из Москвы, если пользователь запросил {city}!
            Верни ответ СТРОГО в формате JSON (без лишнего текста, без markdown-разметки ```json).
            Формат:
            [
              {{"name": "Название места 1", "lat": 55.3838, "lon": 36.7242, "desc": "Краткое описание"}},
              {{"name": "Название места 2", "lat": 55.3845, "lon": 36.7280, "desc": "Краткое описание"}}
            ]
            Сделай 4-5 точек. Используй реальные координаты (широту и долготу) этих мест.
            """
            
            try:
                response = client.chat.completions.create(
                    model="GigaChat-2",
                    messages=[{"role": "user", "content": system_prompt}],
                    temperature=0.1 # Снизили до минимума для точности
                )
                answer = response.choices[0].message.content
                
                clean_json = re.sub(r'```json\n?|\n?```', '', answer).strip()
                places = json.loads(clean_json)
                
                if len(places) > 0:
                    st.session_state['route_places'] = places
                    st.session_state['route_city'] = city
                    st.session_state['city_coords'] = city_coords
                else:
                    st.error("ИИ не смог найти места. Попробуйте изменить интересы.")
                    if 'route_places' in st.session_state:
                        del st.session_state['route_places']
                    
            except json.JSONDecodeError:
                st.error("Ошибка формата: ИИ вернул данные не в том виде. Попробуйте еще раз.")
                st.write("Ответ ИИ:", answer)
            except Exception as e:
                st.error(f"Произошла ошибка: {e}")

# --- Отрисовка результатов ---
if 'route_places' in st.session_state and st.session_state['route_places']:
    places = st.session_state['route_places']
    st.success(f"Маршрут по городу {st.session_state.get('route_city', '')} готов!")
    
    st.subheader("📍 Ваш маршрут:")
    for i, place in enumerate(places):
        st.write(f"**{i+1}. {place['name']}** — {place['desc']}")
    
    # Берем координаты города для центра карты (если они есть)
    saved_city_coords = st.session_state.get('city_coords')
    
    if saved_city_coords:
        # Если нашли город, ставим карту ровно на него
        center_lat, center_lon = saved_city_coords
    else:
        # Иначе берем среднее от точек ИИ
        center_lat = mean([p['lat'] for p in places])
        center_lon = mean([p['lon'] for p in places])
    
    m = folium.Map(location=[center_lat, center_lon], zoom_start=14)
    
    # Кнопка "Показать мое местоположение"
    plugins.LocateControl(
        position='topleft',
        drawCircle=True,
        strings={"title": "Показать мое местоположение"}
    ).add_to(m)
    
    coordinates = []
    for i, place in enumerate(places):
        coordinates.append([place['lat'], place['lon']])
        
        folium.Marker(
            location=[place['lat'], place['lon']],
            popup=f"<b>{i+1}. {place['name']}</b><br>{place['desc']}",
            tooltip=place['name'],
            icon=folium.Icon(color='red', icon='info-sign')
        ).add_to(m)
    
    folium.PolyLine(coordinates, color="blue", weight=3, opacity=0.8).add_to(m)
    
    if len(coordinates) > 1:
        m.fit_bounds(coordinates)
    
    st_folium(m, width=800, height=500, returned_objects=[])
