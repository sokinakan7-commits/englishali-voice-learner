import os
import json
import threading
import urllib.parse
import requests
import arabic_reshaper
from bidi.algorithm import get_display

from kivy.app import App
from kivy.core.text import LabelBase
from kivy.core.audio import SoundLoader
from kivy.clock import Clock
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.label import Label
from kivy.uix.textinput import TextInput
from kivy.uix.button import Button
from kivy.uix.spinner import Spinner
from kivy.uix.scrollview import ScrollView

DICT_URL = "https://api.dictionaryapi.dev/api/v2/entries/en/"
TRANSLATE_URL = "https://api.mymemory.translated.net/get"
# واجهة Google للنطق غير رسمية وقد تتوقف، وتُستخدم هنا لنطق الحروف فقط
TTS_URL = "https://translate.google.com/translate_tts?ie=UTF-8&tl=en&client=tw-ob&q={}"
REMINDER_SEC = 5


def ar_text(text):
    if not text:
        return ""
    return get_display(arabic_reshaper.reshape(text))


def wrap(lbl):
    lbl.size_hint_y = None
    lbl.bind(width=lambda i, w: setattr(i, "text_size", (w, None)))
    lbl.bind(texture_size=lambda i, s: setattr(i, "height", s[1]))
    return lbl


def fetch_dictionary(word):
    try:
        r = requests.get(DICT_URL + word, timeout=10)
    except requests.RequestException:
        return None
    if r.status_code != 200:
        return None
    entry = r.json()[0]
    audios = [p["audio"] for p in entry.get("phonetics", []) if p.get("audio")]
    definition, examples = "", []
    for meaning in entry.get("meanings", []):
        for d in meaning.get("definitions", []):
            if not definition:
                definition = d.get("definition", "")
            if d.get("example") and len(examples) < 3:
                examples.append(d["example"])
    return {"phonetic": entry.get("phonetic", ""), "definition": definition,
            "examples": examples, "audios": audios}


def pick_audio(audios, accent):
    suffix = "-uk" if accent == "British" else "-us"
    for url in audios:
        if suffix in url:
            return url
    return audios[0] if audios else None


def translate_ar(word):
    try:
        r = requests.get(TRANSLATE_URL, params={"q": word, "langpair": "en|ar"}, timeout=10)
        return r.json()["responseData"]["translatedText"]
    except Exception:
        return ""


class LearnerApp(App):

    def build(self):
        LabelBase.register(name="Arabic",
                           fn_regular=os.path.join(os.path.dirname(__file__),
                                                   "NotoNaskhArabic-Regular.ttf"))
        self.data_file = os.path.join(self.user_data_dir, "words.json")
        self.cache_dir = os.path.join(self.user_data_dir, "audio_cache")
        os.makedirs(self.cache_dir, exist_ok=True)

        self.words = self.load_words()
        self.current = None
        self.reminders = []
        self.r_index = 0

        root = BoxLayout(orientation="vertical", padding=20, spacing=10)

        self.hint = wrap(Label(text=ar_text("اكتب حرفاً أو كلمة ثم اضغط Enter"),
                               font_name="Arabic", font_size=18))
        self.entry = TextInput(multiline=False, font_size=28, size_hint_y=None,
                               height=60, halign="center")
        self.entry.bind(text=self.on_text, on_text_validate=self.on_enter)

        self.spinner = Spinner(text="American", values=("American", "British"),
                               size_hint_y=None, height=45)
        self.status = wrap(Label(text="", font_name="Arabic", font_size=16))

        self.word_lbl = wrap(Label(font_size=34, bold=True))
        self.phon_lbl = wrap(Label(font_size=18))
        self.ar_lbl = wrap(Label(font_name="Arabic", font_size=24,
                                 color=(0.07, 0.5, 0.4, 1)))
        self.def_lbl = wrap(Label(font_size=16))
        self.examples_lbl = wrap(Label(font_size=16, color=(0.17, 0.24, 0.31, 1)))

        self.save_btn = Button(text=ar_text("حفظ الكلمة للتذكير"), font_name="Arabic",
                               size_hint_y=None, height=50, disabled=True)
        self.save_btn.bind(on_press=self.save_current)

        reminder_title = wrap(Label(text=ar_text("التذكير:"), font_name="Arabic",
                                    font_size=20, bold=True))
        self.rem_lbl = wrap(Label(font_size=18, color=(0.1, 0.1, 0.4, 1)))

        scroll_content = BoxLayout(orientation="vertical", spacing=8, size_hint_y=None)
        scroll_content.bind(minimum_height=scroll_content.setter("height"))
        for w in (self.word_lbl, self.phon_lbl, self.ar_lbl,
                  self.def_lbl, self.examples_lbl, self.save_btn):
            scroll_content.add_widget(w)
        scroll = ScrollView()
        scroll.add_widget(scroll_content)

        root.add_widget(self.hint)
        root.add_widget(self.entry)
        root.add_widget(self.spinner)
        root.add_widget(self.status)
        root.add_widget(scroll)
        root.add_widget(reminder_title)
        root.add_widget(self.rem_lbl)

        self.refresh_reminders()
        self.next_reminder(0)
        Clock.schedule_interval(self.next_reminder, REMINDER_SEC)
        return root

    # ----- التخزين -----
    def load_words(self):
        if os.path.exists(self.data_file):
            with open(self.data_file, "r", encoding="utf-8") as f:
                return json.load(f)
        return {}

    def save_words(self):
        with open(self.data_file, "w", encoding="utf-8") as f:
            json.dump(self.words, f, ensure_ascii=False, indent=2)

    # ----- الصوت -----
    def play_file(self, path):
        sound = SoundLoader.load(path)
        if sound:
            sound.play()

    def download(self, url, name):
        path = os.path.join(self.cache_dir, name)
        if not os.path.exists(path):
            r = requests.get(url, timeout=10)
            r.raise_for_status()
            with open(path, "wb") as f:
                f.write(r.content)
        return path

    def speak_letter(self, letter):
        def run():
            try:
                url = TTS_URL.format(urllib.parse.quote(letter))
                path = self.download(url, f"letter_{letter}.mp3")
                Clock.schedule_once(lambda dt: self.play_file(path), 0)
            except Exception:
                pass
        threading.Thread(target=run, daemon=True).start()

    # ----- الإدخال -----
    def on_text(self, instance, value):
        text = value.strip()
        if len(text) == 1 and text.isalpha():
            self.word_lbl.text = text.upper()
            self.speak_letter(text)
        elif not text:
            self.clear_result()

    def on_enter(self, instance):
        word = self.entry.text.strip().lower()
        if len(word) <= 1:
            return
        self.status.text = ar_text("جاري البحث...")
        threading.Thread(target=self.lookup_worker, args=(word,), daemon=True).start()

    def lookup_worker(self, word):
        accent = self.spinner.text
        info = fetch_dictionary(word)
        ar = translate_ar(word)
        local = self.words.get(word, {})
        if not ar:
            ar = local.get("ar", "")

        audio_path = None
        if info and info["audios"]:
            url = pick_audio(info["audios"], accent)
            if url:
                try:
                    audio_path = self.download(url, f"{word}_{accent}.mp3")
                except Exception:
                    audio_path = None

        result = {"word": word, "info": info, "ar": ar,
                  "audio": audio_path, "local": local}
        Clock.schedule_once(lambda dt: self.show_result(result), 0)

    def show_result(self, res):
        word, info, ar = res["word"], res["info"], res["ar"]
        if not info and not ar and not res["local"]:
            self.status.text = ar_text("الكلمة غير موجودة أو تعذر الاتصال")
            self.current = None
            self.save_btn.disabled = True
            return

        self.status.text = ""
        self.word_lbl.text = word
        self.phon_lbl.text = info["phonetic"] if info else ""
        self.ar_lbl.text = ar_text(f"المعنى: {ar}") if ar else ""
        self.def_lbl.text = info["definition"] if info else ""
        examples = (info["examples"] if info and info["examples"]
                    else res["local"].get("sentences", []))
        self.examples_lbl.text = "\n".join(examples)

        if res["audio"]:
            self.play_file(res["audio"])
        else:
            self.speak_letter(word)

        self.current = {"word": word, "ar": ar, "sentences": examples}
        self.save_btn.disabled = False

    def clear_result(self):
        for lbl in (self.word_lbl, self.phon_lbl, self.ar_lbl,
                    self.def_lbl, self.examples_lbl):
            lbl.text = ""
        self.save_btn.disabled = True
        self.current = None

    # ----- الحفظ والتذكير -----
    def save_current(self, instance):
        if not self.current or not self.current["sentences"]:
            return
        c = self.current
        self.words[c["word"]] = {"ar": c["ar"], "sentences": c["sentences"]}
        self.save_words()
        self.refresh_reminders()
        self.status.text = ar_text("تم حفظ الكلمة")

    def refresh_reminders(self):
        self.reminders = [s for w in self.words.values() for s in w.get("sentences", [])]
        self.r_index = 0

    def next_reminder(self, dt):
        if self.reminders:
            self.rem_lbl.text = self.reminders[self.r_index]
            self.r_index = (self.r_index + 1) % len(self.reminders)
        else:
            self.rem_lbl.text = ar_text("لا توجد كلمات محفوظة بعد")


if __name__ == "__main__":
    LearnerApp().run()
