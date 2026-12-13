"""Системные тесты доработки «Управление расписанием».

Каждый тест повторяет один тест-кейс из issue: предусловие, данные, шаги и ожидаемый
результат записаны в докстринге. Приложение в каждом тесте поднимается заново на чистой
демо-базе, поэтому тесты независимы. Проверки идут через `expect(...)`: он сам дожидается
состояния страницы, `time.sleep` не нужен.
"""

import re
from datetime import datetime, timedelta, timezone

from playwright.sync_api import Locator, Page, expect

MSK = timezone(timedelta(hours=3))
CLINIC_ID = "1"
DOCTOR_ID = "1"
DOCTOR_NAME = "Соколова Анна Сергеевна"


def day_after(days: int) -> str:
    """Дата в МСК через `days` дней — так же, как её считает приложение."""
    return (datetime.now(MSK).date() + timedelta(days=days)).isoformat()


def open_manage_form(page: Page, day: str) -> None:
    """Открывает «Управление расписанием» и выбирает поликлинику, врача и дату."""
    page.goto("/")
    page.get_by_role("link", name="Управление расписанием").click()
    expect(page.get_by_role("heading", name="Управление расписанием")).to_be_visible()
    page.get_by_label("Поликлиника", exact=True).select_option(CLINIC_ID)
    page.get_by_role("button", name="Показать врачей").click()
    page.get_by_label("Врач").select_option(DOCTOR_ID)
    page.get_by_label("Дата").fill(day)


def submit_interval(
    page: Page,
    *,
    start: str,
    end: str,
    break_start: str = "",
    break_end: str = "",
) -> None:
    """Заполняет интервал и отправляет форму."""
    page.get_by_label("Начало интервала").fill(start)
    page.get_by_label("Окончание интервала").fill(end)
    if break_start:
        page.get_by_label("Перерыв с").fill(break_start)
    if break_end:
        page.get_by_label("Перерыв до").fill(break_end)
    page.get_by_role("button", name="Создать слоты").click()


def open_schedule(page: Page, day: str) -> Locator:
    """Открывает расписание поликлиники на дату и возвращает строки таблицы."""
    page.goto(f"/?clinic_id={CLINIC_ID}&date={day}")
    expect(page.get_by_role("heading", name="Расписание приёмов")).to_be_visible()
    return page.locator("tbody tr")


def row_with_interval(page: Page, interval: str) -> Locator:
    """Строка расписания с указанным интервалом времени."""
    return page.locator("tbody tr").filter(has_text=interval)


def test_tc1_interval_with_break_creates_three_slots(server: str, page: Page) -> None:
    """TC-1. Позитивный: создание слотов на интервал с перерывом.

    Предусловие: приложение запущено с демо-данными; у врача есть слоты на дни
    от «вчера» до «сегодня + 14», поэтому берём дату «сегодня + 20 дней».
    Данные: поликлиника №01, врач Соколова Анна Сергеевна, дата «сегодня + 20 дней»,
    интервал 09:00–11:00, перерыв 10:00–10:30.
    Шаги: открыть «Управление расписанием», выбрать поликлинику и врача, указать дату,
    ввести интервал и перерыв, нажать «Создать слоты», открыть расписание на дату.
    Ожидаемый результат: уведомление «Создано слотов: 3.»; в расписании ровно три
    свободных слота 09:00–09:30, 09:30–10:00, 10:30–11:00, слота 10:00–10:30 нет,
    счётчик «Свободно: 3 из 3», кнопка «Записать» ведёт на форму записи.
    """
    day = day_after(20)
    open_manage_form(page, day)

    submit_interval(page, start="09:00", end="11:00", break_start="10:00", break_end="10:30")

    expect(page.get_by_text("Создано слотов: 3.")).to_be_visible()

    rows = open_schedule(page, day)
    expect(page.get_by_text("Свободно: 3 из 3")).to_be_visible()
    expect(rows).to_have_count(3)
    expect(rows.nth(0)).to_contain_text("09:00")
    expect(rows.nth(0)).to_contain_text("09:30")
    expect(rows.nth(1)).to_contain_text("09:30")
    expect(rows.nth(1)).to_contain_text("10:00")
    expect(rows.nth(2)).to_contain_text("10:30")
    expect(rows.nth(2)).to_contain_text("11:00")
    expect(row_with_interval(page, "10:00 — 10:30")).to_have_count(0)
    for row in (rows.nth(0), rows.nth(1), rows.nth(2)):
        expect(row.get_by_text("Свободно")).to_be_visible()
        expect(row.get_by_role("link", name="Записать")).to_be_visible()

    rows.nth(0).get_by_role("link", name="Записать").click()
    expect(page.get_by_role("heading", name="Запись на приём")).to_be_visible()
    expect(page.get_by_text("09:00 — 09:30")).to_be_visible()
    expect(page.get_by_label("Медицинская карта")).to_be_visible()


def test_tc2_break_outside_interval_is_rejected(server: str, page: Page) -> None:
    """TC-2. Негативный: перерыв выходит за границы рабочего интервала.

    Предусловие: демо-база, поликлиника №01, врач Соколова Анна Сергеевна,
    дата «сегодня + 20 дней» — расписания на неё ещё нет.
    Данные: интервал 09:00–11:00, перерыв 10:30–11:30 (окончание перерыва позже
    окончания интервала).
    Шаги: заполнить форму и отправить её, затем открыть расписание на эту дату.
    Ожидаемый результат: форма остаётся открытой с кодом 422 и сообщением «Перерыв
    должен находиться внутри рабочего интервала.», введённые значения сохранены,
    слоты не созданы — «На эту дату нет расписания».
    """
    day = day_after(20)
    open_manage_form(page, day)

    submit_interval(page, start="09:00", end="11:00", break_start="10:30", break_end="11:30")

    expect(page.get_by_role("alert")).to_have_text(
        "Перерыв должен находиться внутри рабочего интервала."
    )
    expect(page.get_by_label("Начало интервала")).to_have_value("09:00")
    expect(page.get_by_label("Окончание интервала")).to_have_value("11:00")
    expect(page.get_by_label("Перерыв с")).to_have_value("10:30")
    expect(page.get_by_label("Перерыв до")).to_have_value("11:30")
    expect(page.get_by_label("Дата")).to_have_value(day)

    open_schedule(page, day)
    expect(page.get_by_text("На эту дату нет расписания")).to_be_visible()


def test_tc3_single_thirty_minute_interval_next_to_existing_slot(server: str, page: Page) -> None:
    """TC-3. Граничный: ровно 30 минут встык к существующему слоту.

    Предусловие: демо-база, поликлиника №01, врач Соколова Анна Сергеевна,
    дата «сегодня + 5 дней»; у врача на этот день уже есть слоты, в том числе
    10:30–11:00 (всего 6 слотов, все свободны).
    Данные: интервал 11:00–11:30 без перерыва — ровно один слот, начинается в момент
    окончания существующего слота 10:30–11:00.
    Шаги: создать интервал, открыть расписание на дату.
    Ожидаемый результат: уведомление «Создано слотов: 1.», ошибки пересечения нет,
    появляется свободный слот 11:00–11:30 сразу после 10:30–11:00, у врача за день
    становится 7 слотов, прежние слоты на месте.
    """
    day = day_after(5)
    open_manage_form(page, day)

    submit_interval(page, start="11:00", end="11:30")

    expect(page.get_by_text("Создано слотов: 1.")).to_be_visible()

    rows = open_schedule(page, day)
    doctor_rows = rows.filter(has_text=DOCTOR_NAME)
    expect(doctor_rows).to_have_count(7)
    new_row = doctor_rows.filter(has_text="11:00 — 11:30")
    expect(new_row).to_have_count(1)
    expect(new_row.get_by_text("Свободно")).to_be_visible()
    expect(doctor_rows.filter(has_text="10:30 — 11:00").get_by_text("Свободно")).to_be_visible()


def test_tc4_overlap_creates_no_slots_at_all(server: str, page: Page) -> None:
    """TC-4. Негативный: пересечение с существующим слотом — не создаётся ничего.

    Предусловие: демо-база, поликлиника №01, врач Соколова Анна Сергеевна,
    дата «сегодня + 5 дней»; в расписании уже есть слот 10:30–11:00.
    Данные: интервал 10:30–11:30 без перерыва — первый слот совпадает с существующим,
    второй 11:00–11:30 новый.
    Шаги: отправить форму, затем открыть расписание на эту дату.
    Ожидаемый результат: форма возвращается с кодом 409 и сообщением «У врача уже есть
    расписание на это время: <дата> 10:30–11:00.», введённые значения сохранены,
    новый слот 11:00–11:30 не появился: у врача за день по-прежнему 6 слотов.
    """
    day = day_after(5)
    open_manage_form(page, day)

    submit_interval(page, start="10:30", end="11:30")

    expect(
        page.get_by_text(re.compile(r"У врача уже есть расписание на это время: .* 10:30–11:00\."))
    ).to_be_visible()
    expect(page.get_by_label("Начало интервала")).to_have_value("10:30")
    expect(page.get_by_label("Окончание интервала")).to_have_value("11:30")

    rows = open_schedule(page, day)
    doctor_rows = rows.filter(has_text=DOCTOR_NAME)
    expect(doctor_rows).to_have_count(6)
    expect(doctor_rows.filter(has_text="11:00 — 11:30")).to_have_count(0)
