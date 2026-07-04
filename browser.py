import sys
import json
import speech_recognition as sr
from ctypes import *
from contextlib import contextmanager

from PyQt5.QtCore import QUrl, QThread, pyqtSignal
from PyQt5.QtGui import QIcon
from PyQt5.QtWidgets import QApplication, QMainWindow, QToolBar, QAction, QLineEdit
from PyQt5.QtWebEngineWidgets import QWebEngineView, QWebEngineSettings, QWebEngineProfile, QWebEnginePage
from PyQt5.QtWebEngineCore import QWebEngineUrlRequestInterceptor

# ---------------------------------------------------------
# ALSA Error Silencer (Hides Linux Audio Warnings)
# ---------------------------------------------------------
ERROR_HANDLER_FUNC = CFUNCTYPE(None, c_char_p, c_int, c_char_p, c_int, c_char_p)
def py_error_handler(filename, line, function, err, fmt):
    pass
c_error_handler = ERROR_HANDLER_FUNC(py_error_handler)

@contextmanager
def suppress_alsa_warnings():
    try:
        asound = cdll.LoadLibrary('libasound.so.2')
        asound.snd_lib_error_set_handler(c_error_handler)
        yield
        asound.snd_lib_error_set_handler(cast(None, ERROR_HANDLER_FUNC))
    except Exception:
        yield

# ---------------------------------------------------------
# SECURITY: Header Interceptor to Hide Embedded Signature
# ---------------------------------------------------------
class HeaderInterceptor(QWebEngineUrlRequestInterceptor):
    def interceptRequest(self, info):
        # Strip the header that screams "I am an embedded Python script!" to Google
        info.setHttpHeader(b"X-Requested-With", b"")

# ---------------------------------------------------------
# Continuous Command Listener Thread
# ---------------------------------------------------------
class ContinuousVoiceThread(QThread):
    status_update = pyqtSignal(str)
    command_recognized = pyqtSignal(str)
    raw_text_heard = pyqtSignal(str) 

    def run(self):
        recognizer = sr.Recognizer()
        recognizer.energy_threshold = 3500 
        recognizer.dynamic_energy_threshold = True 
        recognizer.pause_threshold = 0.8 
        
        with suppress_alsa_warnings():
            try:
                with sr.Microphone() as source:
                    self.status_update.emit("🎤 Calibrating room noise...")
                    recognizer.adjust_for_ambient_noise(source, duration=2.0)
            except Exception as e:
                self.status_update.emit(f"❌ Mic Error: {str(e)}")
                return

        while True:
            try:
                self.status_update.emit("🎤 Listening...")
                self.raw_text_heard.emit("Waiting for you to speak...")
                
                with suppress_alsa_warnings():
                    with sr.Microphone() as source:
                        audio = recognizer.listen(source, timeout=None, phrase_time_limit=8)
                
                self.status_update.emit("⚙️ Processing...")
                command_text = recognizer.recognize_google(audio).lower()
                
                self.raw_text_heard.emit(f"🗣️ I heard: '{command_text}'")
                self.command_recognized.emit(command_text)
                
                QThread.msleep(1500)
                
            except sr.UnknownValueError:
                continue
            except sr.WaitTimeoutError:
                continue
            except Exception as e:
                print(f"Background thread error: {e}")
                QThread.msleep(2000)

# ---------------------------------------------------------
# SECURITY: Custom Web Page to Handle Permissions
# ---------------------------------------------------------
class SecureWebPage(QWebEnginePage):
    def __init__(self, profile, parent=None):
        super().__init__(profile, parent)
        self.featurePermissionRequested.connect(self.handle_feature_permission)

    def handle_feature_permission(self, url, feature):
        # SECURITY: Auto-deny tracking, camera, and website mic access to prevent spying
        print(f"🔒 Blocked website {url.host()} from accessing feature: {feature}")
        self.setFeaturePermission(url, feature, QWebEnginePage.PermissionDeniedByUser)

    def certificateError(self, error):
        # SECURITY: Do not load pages with broken/invalid SSL certificates
        print(f"🔒 Blocked insecure connection to {error.url().host()}")
        return False

# ---------------------------------------------------------
# Main Browser Application
# ---------------------------------------------------------
class LightweightBrowser(QMainWindow):
    def __init__(self):
        super().__init__()
        
        self.is_listening_active = True
        
        self.setWindowTitle("Smart Voice Browser (Secured)")
        self.setGeometry(100, 100, 1024, 768)
        self.setWindowIcon(QIcon("browser_icon.png"))
        
        # -------------------------------------------------------------
        # SECURITY & BYPASS: Hardened Global Web Settings
        # -------------------------------------------------------------
        settings = QWebEngineSettings.globalSettings()
        settings.setAttribute(QWebEngineSettings.JavascriptEnabled, True)
        settings.setAttribute(QWebEngineSettings.WebGLEnabled, True) 
        settings.setAttribute(QWebEngineSettings.LocalStorageEnabled, True) # Required for Google sign-in sessions
        
        # Security overrides
        settings.setAttribute(QWebEngineSettings.AllowRunningInsecureContent, False) # Block Mixed Content
        settings.setAttribute(QWebEngineSettings.JavascriptCanAccessClipboard, False) # Prevent JS from stealing clipboard
        settings.setAttribute(QWebEngineSettings.LocalContentCanAccessRemoteUrls, False) # Prevent local file execution attacks
        settings.setAttribute(QWebEngineSettings.LocalContentCanAccessFileUrls, False)
        settings.setAttribute(QWebEngineSettings.PluginsEnabled, False) # Disable vulnerable plugins like Flash/PDF
        
        profile = QWebEngineProfile.defaultProfile()
        profile.setPersistentCookiesPolicy(QWebEngineProfile.AllowPersistentCookies)
        
        # Spoof a modern Desktop browser to bypass Google's basic detection
        chrome_user_agent = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
        profile.setHttpUserAgent(chrome_user_agent)
        
        # ATTACH INTERCEPTOR: Completely erases the PyQt "WebView" signature headers
        self.interceptor = HeaderInterceptor()
        profile.setRequestInterceptor(self.interceptor)
        
        # SECURITY: Block automatic downloads
        profile.downloadRequested.connect(self.handle_download)
        
        self.browser = QWebEngineView()
        # Use our secured page handler
        secure_page = SecureWebPage(profile, self.browser)
        self.browser.setPage(secure_page)
        self.browser.setUrl(QUrl("https://duckduckgo.com"))
        self.setCentralWidget(self.browser)
        
        # --- UI Setup ---
        nav_bar = QToolBar("Navigation")
        self.addToolBar(nav_bar)
        
        back_btn = QAction("Back", self)
        back_btn.triggered.connect(self.browser.back)
        nav_bar.addAction(back_btn)
        
        forward_btn = QAction("Forward", self)
        forward_btn.triggered.connect(self.browser.forward)
        nav_bar.addAction(forward_btn)
        
        reload_btn = QAction("Reload", self)
        reload_btn.triggered.connect(self.browser.reload)
        nav_bar.addAction(reload_btn)
        
        self.voice_status_btn = QAction("🎤 Initializing...", self)
        nav_bar.addAction(self.voice_status_btn)
        
        self.url_bar = QLineEdit()
        self.url_bar.returnPressed.connect(self.navigate_to_url)
        nav_bar.addWidget(self.url_bar)

        self.addToolBarBreak() 
        voice_bar = QToolBar("Voice Transcription")
        self.addToolBar(voice_bar)
        
        self.transcription_display = QLineEdit()
        self.transcription_display.setReadOnly(True)
        self.transcription_display.setStyleSheet(
            "font-size: 18px; color: #0056b3; font-weight: bold; background: #e9ecef; padding: 8px;"
        )
        self.transcription_display.setText("Voice engine starting...")
        voice_bar.addWidget(self.transcription_display)
        
        self.browser.urlChanged.connect(self.update_url_bar)
        self.start_voice_engine()

    def handle_download(self, download_item):
        # SECURITY: Automatically cancel downloads to prevent drive-by malware
        print(f"🔒 Blocked automatic download attempt: {download_item.url().toString()}")
        download_item.cancel()

    def start_voice_engine(self):
        self.voice_thread = ContinuousVoiceThread()
        self.voice_thread.status_update.connect(self.update_voice_status_ui)
        self.voice_thread.command_recognized.connect(self.process_voice_command)
        self.voice_thread.raw_text_heard.connect(self.update_live_transcription)
        self.voice_thread.start()

    def update_voice_status_ui(self, status_text):
        self.voice_status_btn.setText(status_text)

    def update_live_transcription(self, raw_text):
        if self.is_listening_active or "🗣️" not in raw_text:
            self.transcription_display.setText(raw_text)

    def navigate_to_url(self, custom_url=None):
        url = custom_url if custom_url else self.url_bar.text()
        
        # SECURITY: Enforce HTTPS by default instead of HTTP
        if not url.startswith("http://") and not url.startswith("https://"):
            url = "https://" + url
        elif url.startswith("http://"):
            print("🔒 Upgrading HTTP connection to HTTPS")
            url = url.replace("http://", "https://", 1)
            
        self.browser.setUrl(QUrl(url))

    def update_url_bar(self, q):
        self.url_bar.setText(q.toString())

    def process_voice_command(self, command):
        
        if not self.is_listening_active:
            if any(word in command for word in ["wake up", "start listening", "start reading"]):
                self.is_listening_active = True
                self.transcription_display.setStyleSheet("font-size: 18px; color: #0056b3; font-weight: bold; background: #e9ecef; padding: 8px;")
                self.transcription_display.setText("✅ Woke up! I am listening again.")
            return 

        if any(word in command for word in ["stop listening", "go to sleep", "shut up"]):
            self.is_listening_active = False
            self.browser.page().runJavaScript("window.speechSynthesis.cancel();")
            self.transcription_display.setStyleSheet("font-size: 18px; color: #721c24; font-weight: bold; background: #f8d7da; padding: 8px;")
            self.transcription_display.setText("💤 I am sleeping. Say 'wake up' to resume.")
            return

        if command.startswith("type"):
            raw_text = command.replace("type", "").strip()
            # SECURITY: Use json.dumps to safely encode text and prevent JS Injection/XSS
            safe_text = json.dumps(raw_text)
            
            js_code = f"""
            (function() {{
                var textToType = {safe_text};
                var active = document.activeElement;
                
                function typeInElement(el, text) {{
                    if (el.value) {{
                        el.value = el.value + ' ' + text; 
                    }} else {{
                        el.value = text; 
                    }}
                    el.dispatchEvent(new Event('input', {{ bubbles: true }}));
                    el.dispatchEvent(new Event('change', {{ bubbles: true }}));
                }}

                if (active && (active.tagName === 'INPUT' || active.tagName === 'TEXTAREA')) {{
                    typeInElement(active, textToType);
                    return true;
                }}
                
                var inputs = document.querySelectorAll('input[type="text"], input[type="search"], textarea');
                if (inputs.length > 0) {{
                    inputs[0].focus();
                    typeInElement(inputs[0], textToType);
                    return true;
                }}
                return false;
            }})();
            """
            self.browser.page().runJavaScript(js_code)

        elif command in ["search", "search it", "enter", "press enter", "submit"]:
            js_code = """
            (function() {
                var el = document.activeElement;
                if (el) {
                    if (el.form) {
                        el.form.submit();
                    } else {
                        var event = new KeyboardEvent('keydown', {key: 'Enter', code: 'Enter', keyCode: 13, which: 13, bubbles: true});
                        el.dispatchEvent(event);
                    }
                }
            })();
            """
            self.browser.page().runJavaScript(js_code)

        elif command.startswith("click"):
            raw_text = command.replace("click", "").strip()
            # SECURITY: Sanitize target string
            safe_text = json.dumps(raw_text)
            
            js_code = f"""
            (function() {{
                var targetText = {safe_text}.toLowerCase();
                var elements = document.querySelectorAll('a, button, [role="button"]');
                for (var i = 0; i < elements.length; i++) {{
                    if (elements[i].innerText.toLowerCase().includes(targetText)) {{
                        elements[i].click();
                        return true;
                    }}
                }}
                return false;
            }})();
            """
            self.browser.page().runJavaScript(js_code)
            
        elif "read page" in command or "read this" in command:
            js_code = """
            (function() {
                window.speechSynthesis.cancel();
                var text = document.body.innerText.substring(0, 1500);
                var msg = new SpeechSynthesisUtterance(text);
                window.speechSynthesis.speak(msg);
            })();
            """
            self.browser.page().runJavaScript(js_code)
            
        elif "stop reading" in command:
            self.browser.page().runJavaScript("window.speechSynthesis.cancel();")
            
        elif "open google" in command:
            self.navigate_to_url("https://www.google.com")
            
        elif any(word in command for word in ["go back", "page back"]):
            self.browser.back()
            
        elif any(word in command for word in ["go forward", "move forward"]):
            self.browser.forward()
            
        elif any(word in command for word in ["reload", "refresh"]):
            self.browser.reload()
            
        elif command.startswith("open ") or command.startswith("go to "):
            target = command.replace("open ", "").replace("go to ", "").strip()
            target = target.replace(" ", "")
            if "." not in target:
                target += ".com"
            self.navigate_to_url(target)
            
        elif "search for" in command:
            query = command.replace("search for", "").strip()
            search_url = f"https://duckduckgo.com/?q={query.replace(' ', '+')}"
            self.navigate_to_url(search_url)

if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setWindowIcon(QIcon("browser_icon.png"))
    window = LightweightBrowser()
    window.show()
    sys.exit(app.exec_())
