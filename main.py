"""Точка входа: связывает хоткеи, захват, модель и интерфейс."""
from __future__ import annotations

import logging
import math
import os
import signal
import subprocess
import sys
import threading
import time

from PyQt6.QtCore import QDir, QLockFile, QObject, QTimer, pyqtSignal
from PyQt6.QtGui import QGuiApplication
from PyQt6.QtWidgets import QApplication, QMessageBox

import capture
import cleanup
from config import ANSWER_MODES, CONFIG_PATH, DEBUG_DIR, icon_hidden, load_api_settings, load_config
from hotkeys import HotkeyManager
from key_dialog import ask_key
from llm_client import Answer, LLMClient, LLMError
from settings_dialog import ask_settings
from tray import Tray
from ui_bar import AnswerBar

log = logging.getLogger("screen_answer")
NOTICE_MS = 2500
WAIT_MARK = "X"  # пауза между вопросами; срок виден в подсказке иконки
LIMIT_MARK = "L"  # лимит сервиса (429); срок тоже в подсказке
ERROR_MARK = "E"  # любая другая ошибка; причина — в подсказке иконки и по клику на бар
MAX_ATTEMPTS = 4
MAX_AUTO_WAIT_SEC = 60  # дольше этого лимит Groq не пережидается, а показывается
RETRY_DELAY_SEC = 1.5
HIDE_DELAY_SEC = 0.08  # время, за которое бар и рамка исчезают с экрана


class Worker(threading.Thread):
    """Фоновый поток с циклом asyncio: захват, сжатие и сеть."""

    def __init__(self):
        super().__init__(name="worker", daemon=True)
        self.loop = asyncio.new_event_loop()

    def run(self) -> None:
        asyncio.set_event_loop(self.loop)
        self.loop.run_forever()
        self.loop.close()

    def submit(self, coroutine):
        return asyncio.run_coroutine_threadsafe(coroutine, self.loop)

    def stop(self, cleanup) -> None:
        async def finish():
            tasks = [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            await cleanup()

        try:
            self.submit(finish()).result(3)
        except Exception:
            log.debug("Ошибка при остановке", exc_info=True)
        self.loop.call_soon_threadsafe(self.loop.stop)
        self.join(2)


class App(QObject):
    # Первый аргумент — номер запроса: ответы на отменённые запросы отбрасываются.
    captured = pyqtSignal(int)
    waiting = pyqtSignal(int, float)
    answered = pyqtSignal(int, object)
    failed = pyqtSignal(int, str, str, float)
    loaded = pyqtSignal()  # фоновая загрузка закончена

    def __init__(self):
        super().__init__()
        self.config, config_error = load_config()
        self.debug = self.config["debug_mode"] is True
        if self.debug:
            DEBUG_DIR.mkdir(exist_ok=True)
            handler = logging.FileHandler(DEBUG_DIR / "debug.log", encoding="utf-8")
            handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
            log.addHandler(handler)
            log.setLevel(logging.DEBUG)

        self.mode = self.config["answer_mode"]
        self.show_bar = self.config["display_mode"] in ("bar", "both")
        self.answer: Answer | None = None
        self.expanded = False
        self.request_id = 0
        self._request_mode = self.mode
        self._future = None
        self._stopped = False
        self._next_allowed = 0.0  # время time.monotonic(), раньше которого запрос не уйдёт
        self._limit_until = 0.0  # до этого времени ждать велит сервис, а не пауза программы
        self._last = ("idle", "Готов", "Готов")
        self._notice_timer = QTimer(self)
        self._notice_timer.setSingleShot(True)
        self._notice_timer.timeout.connect(self._end_notice)
        self._hide_after_notice = False
        self._reset_timer = QTimer(self)
        self._reset_timer.setSingleShot(True)
        self._reset_timer.timeout.connect(self._reset_indicator)

        self.client = LLMClient(load_api_settings(), self.config["llm"])
        self.bar = AnswerBar(self.config["bar"])
        # Без иконки меню открывается только через бар; если и его клавиши отключены, иконка остаётся.
        self.tray = Tray(self.config["display_mode"] != "bar" or not self.config["hotkeys"]["toggle_bar"], self.mode)
        self.selector = capture.RegionSelector()
        self.hotkeys = HotkeyManager(self.config["hotkeys"])

        self.captured.connect(self._on_captured)
        self.waiting.connect(self._on_waiting)
        self.answered.connect(self._on_answered)
        self.failed.connect(self._on_failed)
        self.loaded.connect(self.hotkeys.start)
        self.selector.selected.connect(self.start_request)
        self.bar.clicked.connect(self.toggle_full)
        self.bar.menu_requested.connect(self.tray.menu.popup)
        self.tray.toggle_bar.connect(self.toggle_bar)
        self.tray.toggle_mode.connect(self.toggle_mode)
        self.tray.copy_answer.connect(self.copy_answer)
        self.tray.change_key.connect(self.change_key)
        self.tray.change_settings.connect(self.change_settings)
        self.tray.open_config.connect(self.open_config)
        self.tray.cancel_delete.connect(self.cancel_delete)
        self.tray.quit_requested.connect(QApplication.quit)
        self.hotkeys.triggered.connect(self._on_hotkey)
        self.hotkeys.failed.connect(self._on_hotkeys_failed)

        self.erase_on_exit = False
        self._delete_at = cleanup.deadline()
        # Сверка с часами, а не один таймер на 3 часа: таймер сбивается, когда компьютер спит.
        self._delete_timer = QTimer(self)
        self._delete_timer.timeout.connect(self._check_delete)
        if self._delete_at is not None:
            self.tray.set_delete_time(time.strftime("%H:%M", time.localtime(self._delete_at)))
            self._delete_timer.start(5000)
            cleanup.register_next_logon()  # заново: программу могли перенести в другую папку
            self._session_filter = cleanup.SessionEndFilter(self._on_session_end)
            QApplication.instance().installNativeEventFilter(self._session_filter)

        if config_error:
            self._error(config_error)
        else:
            self._status("idle", "Готов", "Готов")

    def start(self) -> None:
        """Вызывается, когда иконка уже на экране: загружает остальное и включает горячие клавиши."""
        global asyncio
        import asyncio  # загружается долго, а для показа иконки не нужен

        self.worker = Worker()
        self.worker.start()
        self.worker.submit(self._warm_up())

    async def _warm_up(self) -> None:
        """Готовит первый запрос заранее, чтобы он был таким же быстрым, как следующие."""
        try:
            await self.client.warm_up()
            capture.warm_up()
        except Exception:
            # То же самое загрузится при первом запросе, и ошибку покажет уже он.
            log.warning("Ошибка фоновой загрузки", exc_info=True)
        finally:
            # Хуки клавиатуры и мыши ставятся последними: во время загрузки они тормозили бы ввод.
            self.loaded.emit()

    # --- команды ---

    def _on_hotkey(self, action: str) -> None:
        {
            "capture_region": self.capture_region,
            "capture_window": self.capture_window,
            "capture_cursor": self.capture_cursor,
            "capture_cursor_mouse": self.capture_cursor_mouse,
            "toggle_bar": self.toggle_bar,
            "copy_answer": self.copy_answer,
            "toggle_full": self.toggle_full,
        }.get(action, lambda: None)()

    def _on_hotkeys_failed(self, text: str) -> None:
        if str(self.config["hotkeys"]["toggle_bar"]) in text:
            self.tray.set_visible(True)  # иначе до меню и выхода было бы не добраться
        self._error(text)

    def _can_send(self) -> bool:
        """Не даёт отправить второй запрос во время первого и раньше паузы."""
        if self._future is not None:
            return False
        now = time.monotonic()
        wait = self._next_allowed - now
        if wait > 0:
            name, mark = ("Лимит", LIMIT_MARK) if now < self._limit_until else ("Пауза", WAIT_MARK)
            self._notice(f"{name}: {math.ceil(wait)} с", mark)
            return False
        return True

    def capture_region(self) -> None:
        # Проверка до выделения, чтобы не обводить область впустую.
        if self._can_send():
            self.selector.open()

    def capture_window(self) -> None:
        if self.selector.is_active() or not self._can_send():
            return
        try:
            self.start_request(capture.window_rect(capture.foreground_window()), overlay=False)
        except capture.CaptureError as exc:
            self._error(str(exc))

    def capture_cursor(self) -> None:
        if self.selector.is_active() or not self._can_send():
            return
        options = self.config["capture"]
        try:
            self.start_request(
                capture.cursor_rect(options["cursor_radius_x"], options["cursor_radius_y"]),
                capture.cursor_pos(),
                overlay=False,
            )
        except capture.CaptureError as exc:
            self._error(str(exc))

    def capture_cursor_mouse(self) -> None:
        # При выделении области правая кнопка — отмена, а хук её уже перехватил.
        if self.selector.is_active():
            self.selector.cancel()
        else:
            self.capture_cursor()

    def start_request(
        self, rect: capture.Rect, marker: tuple[int, int] | None = None, overlay: bool = True
    ) -> None:
        """overlay — перед снимком на экране была рамка выделения."""
        if not self._can_send():
            return
        self._notice_timer.stop()
        self._reset_timer.stop()
        self.request_id += 1
        self.answer = None
        self.expanded = False
        # Пауза нужна, только если с экрана что-то убирается: рамка выделения или бар.
        delay = HIDE_DELAY_SEC if overlay or self.bar.isVisible() else 0
        self.bar.hide_bar()  # чтобы бар не попал в снимок
        self.bar.next_corner()  # один раз на вопрос: «...», L и ответ появляются в одном месте
        self.tray.set_state("loading", "...")
        self._request_mode = self.mode
        self._future = self.worker.submit(self._process(self.request_id, rect, self.mode, marker, delay))

    async def _ask(self, number: int, image: bytes, mime: str, mode: str) -> Answer:
        """Запрос с повторами того же снимка: после лимита, временного сбоя или обрыва рассуждений."""
        effort, strict_json = None, True
        for attempt in range(MAX_ATTEMPTS):
            try:
                return await self.client.ask(image, mime, mode, effort, strict_json)
            except LLMError as exc:
                if attempt == MAX_ATTEMPTS - 1:
                    raise
                if 0 < exc.retry_after <= MAX_AUTO_WAIT_SEC:
                    delay = exc.retry_after + 0.5
                    self.waiting.emit(number, delay)
                elif exc.truncated and effort is None:
                    effort, delay = "none", 0  # не хватило токенов на рассуждения: спросить без них
                elif exc.bad_json and strict_json:
                    # При temperature 0 тот же запрос дал бы ту же ошибку.
                    strict_json, delay = False, 0
                elif exc.temporary:
                    delay = RETRY_DELAY_SEC
                else:
                    raise
                log.warning("%s, повтор через %.1f с", exc, delay)
            await asyncio.sleep(delay)
        raise AssertionError("недостижимо")

    async def _process(
        self, number: int, rect: capture.Rect, mode: str, marker: tuple[int, int] | None, delay: float
    ) -> None:
        options = self.config["capture"]
        try:
            self.client.check()
            await asyncio.sleep(delay)
            image, mime = await asyncio.to_thread(
                capture.grab,
                rect,
                options["max_width"],
                str(options["format"]),
                options["jpeg_quality"],
                marker,
            )
            self.captured.emit(number)
            started = time.monotonic()
            answer = await self._ask(number, image, mime, mode)
            if self.debug:
                self._save_debug(image, mime, answer, time.monotonic() - started)
            self.answered.emit(number, answer)
        except capture.CaptureError as exc:
            self.failed.emit(number, str(exc), "", 0)
        except LLMError as exc:
            log.warning("%s %s", exc, exc.detail)
            self.failed.emit(number, str(exc), exc.detail, exc.retry_after)
        except Exception as exc:  # программа в трее не должна падать молча
            log.exception("Непредвиденная ошибка")
            self.failed.emit(number, "Err: internal", type(exc).__name__, 0)

    def _save_debug(self, image: bytes, mime: str, answer: Answer, seconds: float) -> None:
        name = time.strftime("%Y%m%d-%H%M%S") + (".png" if mime == "image/png" else ".jpg")
        (DEBUG_DIR / name).write_bytes(image)
        log.debug("%s, %.1f с, ответ: %s. %s", name, seconds, answer.raw or answer.full, self.client.usage)

    def toggle_bar(self) -> None:
        if self.bar.isVisible():
            self.bar.hide_bar()
        else:
            self.bar.show_bar(auto_hide=False)  # открыли вручную — закроют тоже вручную

    def toggle_full(self) -> None:
        if self.answer is None:
            return
        self.expanded = not self.expanded
        self.bar.set_content(self.answer.short, self.answer.full, self.expanded)
        self.bar.show_bar(auto_hide=not self.expanded)

    def toggle_mode(self) -> None:
        self.mode = ANSWER_MODES[(ANSWER_MODES.index(self.mode) + 1) % len(ANSWER_MODES)]
        self.tray.set_mode(self.mode)

    def copy_answer(self) -> None:
        if self.answer is not None:
            # Одна буква в буфере бесполезна: при ошибке копируется причина.
            full = self.expanded or self.answer.full.startswith("Err:")
            text = self.answer.full if full else self.answer.short
            QGuiApplication.clipboard().setText(text)

    def change_key(self) -> None:
        was_hidden = icon_hidden()
        if ask_key():
            if icon_hidden() != was_hidden:
                self.show_bar = True
                self.tray.set_visible(was_hidden or not self.config["hotkeys"]["toggle_bar"])
            self.client.set_api(load_api_settings())
            # Долгий лимит прежнего сервиса к новому не относится, обычная пауза остаётся.
            self._limit_until = 0.0
            self._next_allowed = min(self._next_allowed, time.monotonic() + self.config["cooldown_sec"])

    def change_settings(self) -> None:
        if chosen := ask_settings(self.config):
            style, position, self.config["cooldown_sec"] = chosen  # новая пауза — со следующего вопроса
            self.bar.set_look(style, position)

    def _check_delete(self) -> None:
        if time.time() >= self._delete_at:
            self._delete_timer.stop()
            self.erase_on_exit = True
            QApplication.quit()

    def _on_session_end(self) -> None:
        """Компьютер выключается: ключи и настройки стираются сразу, .exe — при следующем входе."""
        if self._delete_at is None:
            return
        self._delete_at = None
        self._delete_timer.stop()
        cleanup.erase_data()
        QApplication.quit()

    def cancel_delete(self) -> None:
        try:
            cleanup.cancel()
        except OSError:
            self._notice("Не удалось отменить автоудаление")
            return
        self._delete_timer.stop()
        self._delete_at = None
        self.tray.set_delete_time("")

    def open_config(self) -> None:
        try:
            os.startfile(CONFIG_PATH)
        except OSError:
            subprocess.Popen(["notepad.exe", str(CONFIG_PATH)])

    # --- результаты ---

    def _status(self, state: str, short: str, full: str) -> None:
        self._notice_timer.stop()
        self._last = (state, short, full)
        self._update_tray()
        self.bar.set_content(short, full, self.expanded)
        if self.show_bar:
            self.bar.show_bar(auto_hide=state != "loading")

    def _error(self, status: str, detail: str = "", mark: str = ERROR_MARK) -> None:
        """На экране только буква, причина открывается так же, как полный ответ."""
        self.answer = Answer(mark, f"{status}\n{detail}" if detail else status)
        self.expanded = False
        self._status("error", self.answer.short, self.answer.full)

    def _update_tray(self) -> None:
        state, short, full = self._last
        if state == "error":
            short = full.splitlines()[0]
        # С готовой цифрой подсказка содержит только её; остаток лимитов виден при ошибке и в логе.
        limits = self.client.limits if state == "error" else ""
        self.tray.set_state(state, "\n".join(filter(None, (short, limits))))

    def _notice(self, text: str, mark: str = WAIT_MARK) -> None:
        """Короткое сообщение, после которого возвращается прежний ответ."""
        if not self._notice_timer.isActive():
            self._hide_after_notice = not self.bar.isVisible()
        self.tray.set_state(self._last[0], text)
        if self.show_bar:
            self.bar.set_content(mark, mark, False)
            self.bar.show_bar(auto_hide=False)
        self._notice_timer.start(NOTICE_MS)

    def _end_notice(self) -> None:
        self._update_tray()
        self.bar.set_content(self._last[1], self._last[2], self.expanded)
        if self.bar.isVisible():
            if self._hide_after_notice:
                self.bar.hide_bar()
            else:
                self.bar.show_bar(auto_hide=not self.expanded)

    def _on_captured(self, number: int) -> None:
        if number == self.request_id:
            self._next_allowed = time.monotonic() + self.config["cooldown_sec"]
            self._status("loading", "...", "...")

    def _on_waiting(self, number: int, seconds: float) -> None:
        if number == self.request_id:
            self._limit_until = time.monotonic() + seconds
            self._next_allowed = max(
                self._next_allowed, time.monotonic() + seconds + self.config["cooldown_sec"]
            )
            self._status("loading", LIMIT_MARK, LIMIT_MARK)
            self.tray.set_state("loading", f"Лимит, повтор через {math.ceil(seconds)} с")

    def _on_answered(self, number: int, answer: Answer) -> None:
        if number == self.request_id:
            self._future = None
            self.answer = answer
            state = answer.short if self._request_mode == "digit" else "done"
            self._status(state, answer.short, answer.full)
            self._start_reset()

    def _on_failed(self, number: int, status: str, detail: str, retry_after: float) -> None:
        if number == self.request_id:
            self._future = None
            mark = LIMIT_MARK if status == "Err: 429" else ERROR_MARK
            if retry_after:
                self._limit_until = time.monotonic() + retry_after
                self._next_allowed = max(self._next_allowed, time.monotonic() + retry_after)
                status += f", пауза {math.ceil(retry_after)} с"
            self._error(status, detail, mark)
            self._start_reset()

    def _start_reset(self) -> None:
        seconds = float(self.config["bar"]["auto_hide_sec"])
        if seconds > 0:
            self._reset_timer.start(int(seconds * 1000))

    def _reset_indicator(self) -> None:
        """Убирает ответ и с иконки. Пока бар открыт или идёт сообщение о паузе — ждёт."""
        if self.bar.isVisible() or self._notice_timer.isActive():
            self._reset_timer.start(300)
            return
        self._last = ("idle", "Готов", "Готов")
        self._update_tray()
        self.bar.set_content("Готов", "Готов", False)
        self.expanded = False

    def shutdown(self) -> None:
        if self._stopped:
            return
        self._stopped = True
        self.request_id += 1
        self.hotkeys.stop()
        self.selector.cancel()
        self.worker.stop(self.client.close)
        self.bar.hide_bar()
        self.tray.hide()


def main() -> int:
    if sys.platform != "win32":
        print("Программа работает только в Windows 10/11.")
        return 1
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    if cleanup.ERASE_FLAG in sys.argv[1:]:
        cleanup.erase()  # запуск из RunOnce после выключения компьютера
        return 0
    # Вторая копия осталась бы без горячих клавиш. Замок упавшей программы снимается сам.
    lock = QLockFile(QDir.temp().filePath("screen-answer.lock"))
    lock.setStaleLockTime(0)
    if not lock.tryLock(100):
        where = "Кружок скрыт. Меню: Ctrl+Alt+H, затем правый клик по надписи." if icon_hidden() else "Иконка — возле часов."
        QMessageBox.information(None, "Screen Answer", "Программа уже запущена. " + where)
        return 1
    delete_at = cleanup.deadline()
    if delete_at is not None and time.time() >= delete_at:
        cleanup.erase()  # срок вышел, пока программа была закрыта
        return 0
    settings = load_api_settings()
    if not settings.api_key and not ask_key(first_run=True):
        return 0
    controller = App()
    app.aboutToQuit.connect(controller.shutdown)
    app.processEvents()  # нарисовать иконку и бар до загрузки тяжёлых библиотек
    controller.start()
    # Пустой таймер даёт Python обработать Ctrl+C в консоли, пока работает цикл Qt.
    signal.signal(signal.SIGINT, lambda *_: app.quit())
    pulse = QTimer()
    pulse.timeout.connect(lambda: None)
    pulse.start(300)
    code = app.exec()
    if controller.erase_on_exit:
        controller.shutdown()
        cleanup.erase()
    return code


if __name__ == "__main__":
    sys.exit(main())
