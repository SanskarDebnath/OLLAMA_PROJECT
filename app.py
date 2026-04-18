import queue
import re
import threading
from dataclasses import dataclass
from time import perf_counter
from tkinter import BOTH, END, LEFT, RIGHT, VERTICAL, WORD, X, Y, Canvas, Frame, Label, Scrollbar, Text, Tk
from tkinter import ttk

import chromadb

from chat_with_docs import ChatConfig, ask_question


@dataclass
class ResponseChunk:
    kind: str  # "text" or "code"
    content: str
    language: str = ""


class ChatApp:
    def __init__(self, root: Tk):
        self.root = root
        self.root.title("Local Doc Chat")
        self.root.geometry("980x720")
        self.root.configure(bg="#f5f5f7")  # Apple-style light gray background

        self.config = ChatConfig()
        self.collection = self._load_collection()

        self.response_queue: queue.Queue[tuple[str, str]] = queue.Queue()
        self.worker_thread: threading.Thread | None = None
        self.thinking_start: float | None = None
        self.thinking_job: str | None = None
        self.thinking_row_frame: Frame | None = None
        self.thinking_label: Label | None = None

        self._build_ui()
        self.root.after(120, self._poll_response_queue)

    def _load_collection(self):
        client = chromadb.PersistentClient(path=self.config.db_dir)
        return client.get_or_create_collection(name=self.config.collection_name)

    def _build_ui(self) -> None:
        # Main container with subtle gradient effect (simulated with solid color)
        container = Frame(self.root, bg="#f5f5f7")
        container.pack(fill=BOTH, expand=True)

        # Header with translucent glass effect (simulated with solid light color)
        header = Frame(container, bg="#ffffff", height=56)
        header.pack(fill=X)
        header.pack_propagate(False)
        
        # Add subtle border to header
        header_border = Frame(header, bg="#e8e8ed", height=1)
        header_border.pack(side="bottom", fill=X)
        
        Label(
            header,
            text="Document Chat",
            bg="#ffffff",
            fg="#1d1d1f",
            font=("SF Pro Display", 15, "bold"),
        ).pack(side=LEFT, padx=20, pady=14)

        # Chat area with clean white background
        chat_wrap = Frame(container, bg="#f5f5f7")
        chat_wrap.pack(fill=BOTH, expand=True, padx=20, pady=(16, 12))

        self.chat_canvas = Canvas(chat_wrap, bg="#f5f5f7", highlightthickness=0)
        self.scrollbar = Scrollbar(
            chat_wrap, 
            orient=VERTICAL, 
            command=self.chat_canvas.yview,
            bg="#f5f5f7",
            troughcolor="#e8e8ed",
            activebackground="#d2d2d7"
        )
        self.messages_frame = Frame(self.chat_canvas, bg="#f5f5f7")

        self.messages_frame.bind(
            "<Configure>",
            lambda _: self.chat_canvas.configure(scrollregion=self.chat_canvas.bbox("all")),
        )

        self.chat_canvas.create_window((0, 0), window=self.messages_frame, anchor="nw")
        self.chat_canvas.configure(yscrollcommand=self.scrollbar.set)

        self.chat_canvas.pack(side=LEFT, fill=BOTH, expand=True)
        self.scrollbar.pack(side=RIGHT, fill=Y)

        # Input area with card-like design
        input_wrap = Frame(container, bg="#f5f5f7")
        input_wrap.pack(fill=X, padx=20, pady=(0, 16))

        # Create a white card for input area
        input_card = Frame(input_wrap, bg="#ffffff")
        input_card.pack(fill=X)
        
        # Add subtle shadow effect with borders
        input_card.configure(highlightbackground="#e8e8ed", highlightthickness=1)

        self.input_box = Text(
            input_card,
            height=4,
            wrap=WORD,
            bg="#ffffff",
            fg="#1d1d1f",
            insertbackground="#007aff",  # Apple blue cursor
            relief="flat",
            font=("SF Pro Text", 11),
            padx=16,
            pady=12,
            borderwidth=0,
            highlightthickness=0,
        )
        self.input_box.pack(side=LEFT, fill=X, expand=True, padx=(0, 12), pady=4)
        self.input_box.bind("<Return>", self._on_enter_pressed)
        self.input_box.bind("<Shift-Return>", self._on_shift_enter_pressed)

        # Custom styled send button
        send_button = ttk.Button(
            input_card, 
            text="Send", 
            command=self.send_message,
            style="Apple.TButton"
        )
        send_button.pack(side=RIGHT, padx=(0, 16), pady=8)
        self.send_button = send_button

        # Configure ttk styles for Apple-like appearance
        self._configure_styles()

        self._add_welcome_message()

    def _configure_styles(self) -> None:
        style = ttk.Style()
        style.theme_use("clam")
        
        # Apple-style button
        style.configure(
            "Apple.TButton",
            background="#007aff",
            foreground="#ffffff",
            borderwidth=0,
            focuscolor="none",
            font=("SF Pro Text", 10, "bold"),
            padding=(16, 8),
            relief="flat"
        )
        style.map(
            "Apple.TButton",
            background=[("active", "#0051d5"), ("pressed", "#0051d5")],
            foreground=[("active", "#ffffff"), ("pressed", "#ffffff")],
            relief=[("pressed", "flat"), ("active", "flat")],
        )
        
        # Configure scrollbar style
        style.configure(
            "Vertical.TScrollbar",
            background="#f5f5f7",
            troughcolor="#e8e8ed",
            borderwidth=0,
            arrowcolor="#86868b",
            arrowsize=14
        )
        style.map(
            "Vertical.TScrollbar",
            background=[("active", "#d2d2d7")],
            arrowcolor=[("active", "#1d1d1f")]
        )

    def _add_welcome_message(self) -> None:
        text = (
            "Ask questions about your indexed documents.\n"
            "Responses are grounded on your local vector DB."
        )
        self._add_assistant_message(text)

    def _on_enter_pressed(self, event):
        self.send_message()
        return "break"

    def _on_shift_enter_pressed(self, event):
        self.input_box.insert(END, "\n")
        return "break"

    def send_message(self) -> None:
        question = self.input_box.get("1.0", END).strip()
        if not question:
            return
        if self.worker_thread and self.worker_thread.is_alive():
            return

        self.input_box.delete("1.0", END)
        self._add_user_message(question)
        self._show_thinking_message()
        self._set_input_state(enabled=False)

        self.worker_thread = threading.Thread(
            target=self._ask_in_background,
            args=(question,),
            daemon=True,
        )
        self.worker_thread.start()

    def _ask_in_background(self, question: str) -> None:
        try:
            answer = ask_question(self.collection, question, self.config)
            self.response_queue.put(("ok", answer))
        except Exception as exc:
            self.response_queue.put(("error", str(exc)))

    def _poll_response_queue(self) -> None:
        try:
            status, payload = self.response_queue.get_nowait()
        except queue.Empty:
            self.root.after(120, self._poll_response_queue)
            return

        self._hide_thinking_message()
        self._set_input_state(enabled=True)

        if status == "ok":
            self._add_assistant_message(payload)
        else:
            self._add_assistant_message(f"Error: {payload}")

        self.root.after(120, self._poll_response_queue)

    def _set_input_state(self, enabled: bool) -> None:
        state = "normal" if enabled else "disabled"
        self.input_box.configure(state=state)
        self.send_button.configure(state=state)
        if enabled:
            self.input_box.focus_set()

    def _show_thinking_message(self) -> None:
        row = Frame(self.messages_frame, bg="#f5f5f7")
        row.pack(fill=X, pady=8, anchor="w")

        bubble = Frame(row, bg="#ffffff")
        bubble.pack(side=LEFT, anchor="w")
        
        # Add subtle shadow/border to bubble
        bubble.configure(highlightbackground="#e8e8ed", highlightthickness=1)
        
        inner = Frame(bubble, bg="#ffffff", padx=16, pady=12)
        inner.pack()

        label = Label(
            inner,
            text="Assistant is thinking",
            bg="#ffffff",
            fg="#86868b",
            justify=LEFT,
            font=("SF Pro Text", 10, "italic"),
        )
        label.pack(anchor="w")

        self.thinking_row_frame = row
        self.thinking_label = label
        self.thinking_start = perf_counter()
        self._animate_thinking()
        self._scroll_to_bottom()

    def _animate_thinking(self) -> None:
        if not self.thinking_label or self.thinking_start is None:
            return
        elapsed = perf_counter() - self.thinking_start
        dot_count = int(elapsed * 3) % 4
        dots = "." * dot_count
        self.thinking_label.config(text=f"Assistant is thinking{dots} ({elapsed:.1f}s)")
        self.thinking_job = self.root.after(250, self._animate_thinking)

    def _hide_thinking_message(self) -> None:
        if self.thinking_job:
            self.root.after_cancel(self.thinking_job)
            self.thinking_job = None
        self.thinking_start = None
        self.thinking_label = None
        if self.thinking_row_frame:
            self.thinking_row_frame.destroy()
            self.thinking_row_frame = None

    def _add_user_message(self, text: str) -> None:
        row = Frame(self.messages_frame, bg="#f5f5f7")
        row.pack(fill=X, pady=8, anchor="e")

        bubble = Frame(row, bg="#007aff")
        bubble.pack(side=RIGHT, anchor="e")

        label = Label(
            bubble,
            text=text,
            wraplength=640,
            bg="#007aff",
            fg="#ffffff",
            justify=LEFT,
            font=("SF Pro Text", 11),
            padx=16,
            pady=10,
        )
        label.pack(anchor="e")
        self._scroll_to_bottom()

    def _add_assistant_message(self, text: str) -> None:
        row = Frame(self.messages_frame, bg="#f5f5f7")
        row.pack(fill=X, pady=8, anchor="w")

        bubble = Frame(row, bg="#ffffff")
        bubble.pack(side=LEFT, anchor="w")
        
        # Add subtle border for definition
        bubble.configure(highlightbackground="#e8e8ed", highlightthickness=1)

        content_frame = Frame(bubble, bg="#ffffff", padx=16, pady=12)
        content_frame.pack()

        for part in self._split_response(text):
            if part.kind == "text":
                if part.content.strip():
                    Label(
                        content_frame,
                        text=part.content.strip(),
                        wraplength=700,
                        bg="#ffffff",
                        fg="#1d1d1f",
                        justify=LEFT,
                        font=("SF Pro Text", 11),
                    ).pack(anchor="w", pady=(0, 8))
            else:
                self._add_code_block(content_frame, part.content, part.language)

        self._scroll_to_bottom()

    def _add_code_block(self, parent: Frame, code: str, language: str) -> None:
        code_frame = Frame(parent, bg="#1e1e1e")
        code_frame.pack(fill=X, expand=True, pady=(4, 8))
        
        # Code header with language indicator
        header = Frame(code_frame, bg="#2d2d2d", height=28)
        header.pack(fill=X)
        header.pack_propagate(False)
        
        title_text = f" {language} " if language else " Code "
        Label(
            header,
            text=title_text,
            bg="#2d2d2d",
            fg="#cccccc",
            justify=LEFT,
            font=("SF Mono", 10),
            padx=12,
        ).pack(side=LEFT, pady=4)

        # Code content
        lines = code.rstrip("\n").splitlines()
        height = min(max(len(lines), 4), 20)
        code_box = Text(
            code_frame,
            height=height,
            wrap="none",
            bg="#1e1e1e",
            fg="#d4d4d4",
            insertbackground="#d4d4d4",
            relief="flat",
            font=("SF Mono", 10),
            padx=12,
            pady=10,
            borderwidth=0,
        )
        code_box.insert("1.0", code.strip("\n"))
        code_box.configure(state="disabled")
        code_box.pack(fill=X, expand=True)

    def _split_response(self, text: str) -> list[ResponseChunk]:
        pattern = re.compile(r"```([^\n`]*)\n(.*?)```", re.DOTALL)
        chunks: list[ResponseChunk] = []
        cursor = 0
        for match in pattern.finditer(text):
            start, end = match.span()
            if start > cursor:
                chunks.append(ResponseChunk(kind="text", content=text[cursor:start]))
            language = match.group(1).strip()
            code = match.group(2)
            chunks.append(ResponseChunk(kind="code", content=code, language=language))
            cursor = end
        if cursor < len(text):
            chunks.append(ResponseChunk(kind="text", content=text[cursor:]))
        return chunks

    def _scroll_to_bottom(self) -> None:
        self.root.update_idletasks()
        self.chat_canvas.yview_moveto(1.0)


def main() -> None:
    root = Tk()
    app = ChatApp(root)
    app.input_box.focus_set()
    root.mainloop()


if __name__ == "__main__":
    main()