"""ArchCalc AI — учебный прототип: Gemini понимает запросы, Python проверяет и считает."""
import json
import math
import os
from pathlib import Path

import streamlit as st
from calculations import calculate, VALID_TASKS

BASE = Path(__file__).resolve().parent
KNOWLEDGE = json.loads((BASE / "knowledge_base.json").read_text(encoding="utf-8"))

st.set_page_config(page_title="ArchCalc AI", page_icon="📐", layout="centered")
st.title("📐 ArchCalc AI")
st.caption("Учебный ИИ-помощник по архитектурным расчётам · прототип КТ4")


def secret(key, default=""):
    try:
        return st.secrets.get(key, os.getenv(key, default))
    except (FileNotFoundError, KeyError):
        return os.getenv(key, default)
    except Exception:
        return os.getenv(key, default)


API_KEY = secret("GEMINI_API_KEY")
MODEL = secret("GEMINI_MODEL", "gemini-3.5-flash-lite")

st.info(
    "Поддерживаемые задачи: площадь и объём прямоугольного помещения, "
    "размеры на чертеже в заданном масштабе, а также перевод размера "
    "с одного масштаба чертежа на другой."
)
if API_KEY:
    st.success(f"ИИ-подключение настроено · модель: {MODEL}")
else:
    st.warning(
        "ИИ пока не подключён: добавьте GEMINI_API_KEY в настройки. "
        "Ниже доступны отдельные точные Python-расчёты без ИИ."
    )


def gemini_client():
    from google import genai
    return genai.Client(api_key=API_KEY)


def interpret_request(text):
    """Gemini классифицирует запрос и извлекает числа, НЕ выполняя математику."""
    client = gemini_client()
    instructions = f"""Ты — маршрутизатор запросов учебного ArchCalc AI.
Справочник приложения: {json.dumps(KNOWLEDGE, ensure_ascii=False)}

Верни ТОЛЬКО один JSON-объект без Markdown и комментариев с ключами:
{{"tasks":["area","volume","scale"],"length_m":5,"width_m":4,"height_m":3,"scale_denominator":100,"drawing_length_mm":null,"source_scale_denominator":null,"target_scale_denominator":null}}

Поддерживаются ТОЛЬКО четыре типа задачи:
- area: площадь прямоугольного пола по реальной длине и ширине;
- volume: объём прямоугольного помещения по реальной длине, ширине и высоте;
- scale: размеры на чертеже при переводе РЕАЛЬНЫХ метров в ОДИН заданный масштаб 1:n;
- rescale: пересчёт УЖЕ ИЗМЕРЕННОГО размера на чертеже из масштаба 1:n1 в 1:n2.

Правила:
- В tasks указывай только виды расчётов, которые пользователь запросил.
- Переводи реальные длину, ширину и высоту в метры (300 см → 3 м, 4000 мм → 4 м).
- При rescale укажи drawing_length_mm (размер на ИСХОДНОМ чертеже, в мм),
  source_scale_denominator (n1) и target_scale_denominator (n2).
- Пример rescale: «75 мм на чертеже 1:100 переведи в масштаб 1:150» означает
  tasks=["rescale"], drawing_length_mm=75, source_scale_denominator=100,
  target_scale_denominator=150. НЕ считай 75 мм реальным размером.
- Если размер на чертеже указан в сантиметрах, переведи его в миллиметры: 7,5 см → 75 мм.
- Если какого-либо параметра нет, возвращай null. Ничего не придумывай.
- Для масштаба 1:100 соответствующий знаменатель равен 100.
- Высота не обязательна для площади.
- Если задача не поддерживается, верни tasks: [].
- Не выполняй расчёты, не утверждай соответствие строительным нормам и не обращайся к внешним источникам.
"""
    response = client.models.generate_content(
        model=MODEL,
        contents=instructions + "\nЗАПРОС ПОЛЬЗОВАТЕЛЯ: " + text,
        config={"response_mime_type": "application/json", "temperature": 0},
    )
    raw = (response.text or "").strip()
    if raw.startswith("```"):
        raw = raw.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
    parsed = json.loads(raw)
    if not isinstance(parsed, dict):
        raise ValueError("ИИ вернул некорректный формат данных")
    tasks = parsed.get("tasks", [])
    if not isinstance(tasks, list):
        raise ValueError("ИИ неверно определил список расчётов")
    parsed["tasks"] = [t for t in tasks if t in (*VALID_TASKS, "rescale")]
    return parsed


def positive_number(value, label):
    """Проверка чисел до вычислений, с читаемыми ошибками для пользователя."""
    if value is None:
        return None
    if isinstance(value, bool):
        raise ValueError(f"{label}: требуется число")
    try:
        number = float(str(value).replace(",", "."))
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label}: требуется число") from exc
    if not math.isfinite(number) or number <= 0 or number > 1_000_000:
        raise ValueError(f"{label}: укажите положительное число не больше 1 000 000")
    return number


def rescale_drawing(drawing_length_mm, source_scale, target_scale):
    """Перенос длины на чертеже между масштабами; физическая длина неизменна."""
    length = positive_number(drawing_length_mm, "Размер на исходном чертеже (мм)")
    old = positive_number(source_scale, "Исходный знаменатель масштаба")
    new = positive_number(target_scale, "Новый знаменатель масштаба")
    missing = []
    if length is None:
        missing.append("размер на исходном чертеже (мм)")
    if old is None:
        missing.append("исходный масштаб 1:n")
    if new is None:
        missing.append("новый масштаб 1:n")
    if missing:
        return [], missing
    value = length * old / new
    return [{
        "label": f"Размер на чертеже 1:{new:g}",
        "value": round(value, 6),
        "unit": "мм",
        "formula": "l₂ = l₁ × n₁ / n₂",
        "substitution": f"l₂ = {length:g} × {old:g} / {new:g} = {value:g} мм",
    }], []


def calculate_request(parsed):
    """Вызывает старые проверенные функции и новый пересчёт масштаба."""
    tasks = parsed.get("tasks", [])
    if not isinstance(tasks, list):
        raise ValueError("Некорректный список расчётов")
    standard_tasks = [t for t in tasks if t in VALID_TASKS]
    results, missing = (calculate({**parsed, "tasks": standard_tasks})
                        if standard_tasks else ([], []))
    if "rescale" in tasks:
        extra, extra_missing = rescale_drawing(
            parsed.get("drawing_length_mm"),
            parsed.get("source_scale_denominator"),
            parsed.get("target_scale_denominator"),
        )
        results.extend(extra)
        missing.extend(extra_missing)
    return results, list(dict.fromkeys(missing))


def explain_with_ai(request, results):
    client = gemini_client()
    payload = json.dumps(results, ensure_ascii=False)
    response = client.models.generate_content(
        model=MODEL,
        contents=(
            "Ты учебный помощник начинающим архитекторам. Объясни результаты простым русским языком "
            "в 3–5 предложениях. Пользуйся только заданными вычисленными цифрами, формулами и параметрами: "
            "не меняй значения, не вводи новые нормативы и не утверждай соответствие СН РК или СП РК. "
            f"Запрос: {request}\nВычисленные результаты: {payload}"
        ),
    )
    return (response.text or "").strip()


st.subheader("Запрос обычным текстом")
request = st.text_area(
    "Опишите задачу",
    value=(
        "Комната длиной 5 метров, шириной 4 метра и высотой 3 метра. "
        "Вычисли площадь пола, объём и размеры комнаты на чертеже в масштабе 1:100."
    ),
    height=110,
)

if st.button("✨ Рассчитать через ИИ", type="primary", use_container_width=True):
    if not API_KEY:
        st.error("Для анализа обычного текста нужно подключение Gemini API.")
    elif not request.strip():
        st.error("Введите запрос.")
    else:
        try:
            with st.spinner("ИИ разбирает запрос, Python выполняет расчёты..."):
                parsed = interpret_request(request)
                results, missing = calculate_request(parsed)
            st.subheader("Как ИИ понял запрос")
            st.json(parsed)
            if missing:
                st.warning("Не хватает исходных данных: " + ", ".join(missing) + ". Уточните запрос.")
            if results:
                st.subheader("Результаты вычислений Python")
                for item in results:
                    st.metric(item["label"], f'{item["value"]:g} {item["unit"]}')
                    st.caption(f'{item["formula"]} · {item["substitution"]}')
                st.subheader("Объяснение ИИ")
                try:
                    with st.spinner("ИИ формулирует объяснение..."):
                        explanation = explain_with_ai(request, results)
                    if explanation:
                        st.write(explanation)
                    else:
                        st.warning("ИИ не вернул объяснение. Результаты Python показаны выше.")
                except Exception:
                    st.warning("Пояснение ИИ сейчас недоступно. Результаты расчётов Python показаны выше.")
            elif not missing:
                st.warning("Пока поддерживаются только площадь, объём и операции с масштабом чертежа.")
        except ValueError as exc:
            st.error(f"Проверьте исходные данные: {exc}")
        except Exception as exc:
            st.error("Не удалось выполнить запрос. Возможно, временно недоступна модель или API.")
            with st.expander("Техническая информация"):
                st.code(f"{type(exc).__name__}: {exc}")

st.divider()
with st.container(border=True):
    st.subheader("📏 Перевести размер между масштабами")
    st.caption("Здесь вводится именно размер НА ЧЕРТЕЖЕ, а не реальная длина объекта.")
    drawing_mm = st.number_input("Размер на исходном чертеже, мм", min_value=0.01, value=75.0, step=1.0)
    col_old, col_new = st.columns(2)
    with col_old:
        scale_from = st.number_input("Исходный масштаб 1:", min_value=1, value=100, step=10)
    with col_new:
        scale_to = st.number_input("Новый масштаб 1:", min_value=1, value=150, step=10)
    if st.button("Пересчитать масштаб"):
        items, _ = rescale_drawing(drawing_mm, scale_from, scale_to)
        item = items[0]
        st.success(f'{item["label"]}: {item["value"]:g} {item["unit"]}')
        st.write(item["substitution"])

# expanded=True предотвращает исчезновение/сворачивание формы после нажатия кнопки.
with st.expander("🔧 Проверить формулы вручную (без ИИ)", expanded=True):
    st.caption("Этот режим проверяет Python-формулы; он не заменяет работу нейросети.")
    col1, col2, col3 = st.columns(3)
    with col1:
        length = st.number_input("Длина, м", min_value=0.01, value=5.0, step=0.5)
    with col2:
        width = st.number_input("Ширина, м", min_value=0.01, value=4.0, step=0.5)
    with col3:
        height = st.number_input("Высота, м", min_value=0.01, value=3.0, step=0.5)
    scale = st.number_input("Масштаб 1:", min_value=1, value=100, step=10)
    if st.button("Проверить вычисления"):
        results, _ = calculate({
            "tasks": ["area", "volume", "scale"],
            "length_m": length,
            "width_m": width,
            "height_m": height,
            "scale_denominator": scale,
        })
        for item in results:
            st.write(f'**{item["label"]}: {item["value"]:g} {item["unit"]}** — {item["substitution"]}')

st.divider()
st.caption("⚠️ Учебный прототип. Не предназначен для расчёта несущих конструкций или подтверждения соответствия строительным нормам.")
