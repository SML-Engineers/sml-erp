import { useRef, useState, type ChangeEvent, type DragEvent, type InputHTMLAttributes } from "react";
import { useTranslation } from "react-i18next";

type Props = Omit<InputHTMLAttributes<HTMLInputElement>, "type">;

/** True when `file` is one of the kinds an input's `accept` names (".xlsx", "image/*", "application/pdf"). */
export function accepts(accept: string | undefined, file: File): boolean {
  const kinds = (accept ?? "")
    .split(",")
    .map((k) => k.trim().toLowerCase())
    .filter(Boolean);
  if (kinds.length === 0) return true;
  const name = file.name.toLowerCase();
  const type = (file.type || "").toLowerCase();
  return kinds.some((kind) => {
    if (kind.startsWith(".")) return name.endsWith(kind);
    if (kind.endsWith("/*")) return type.startsWith(kind.slice(0, -1));
    return type === kind;
  });
}

const KIND_NAMES: Record<string, string> = {
  "application/pdf": "PDF",
  "image/jpeg": "JPG",
  ".jpeg": "JPG",
  "image/png": "PNG",
  "image/*": "JPG, PNG",
  "text/csv": "CSV",
  "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": "XLSX",
};

/** The kinds an `accept` names, as people know them: "PDF, JPG, PNG". */
export function kindNames(accept: string | undefined): string {
  const names = (accept ?? "")
    .split(",")
    .map((k) => k.trim().toLowerCase())
    .filter(Boolean)
    .flatMap((k) => (KIND_NAMES[k] ?? (k.startsWith(".") ? k.slice(1).toUpperCase() : "")).split(", "))
    .filter(Boolean);
  return [...new Set(names)].join(", ");
}

/**
 * A file box that takes a file dropped on it as well as one chosen with the button. It is
 * used in place of `<input type="file">` everywhere, with the same props: a dropped file
 * reaches the page's own `onChange`, so it goes through exactly the same steps (and the same
 * server checks) as a chosen one. A file of the wrong kind, or several where one is
 * expected, is refused here with a message instead of being sent.
 */
export default function FileInput({ onChange, className, ...props }: Props) {
  const { t } = useTranslation();
  const input = useRef<HTMLInputElement>(null);
  const [dragging, setDragging] = useState(false);
  const [problem, setProblem] = useState("");
  const off = Boolean(props.disabled);

  const over = (event: DragEvent<HTMLSpanElement>) => {
    if (off || !Array.from(event.dataTransfer.types).includes("Files")) return;
    event.preventDefault();
    event.dataTransfer.dropEffect = "copy";
    setDragging(true);
  };

  const drop = (event: DragEvent<HTMLSpanElement>) => {
    event.preventDefault();
    setDragging(false);
    const box = input.current;
    if (off || !box) return;
    const list = event.dataTransfer.files;
    const files = Array.from(list);
    if (files.length === 0) return;
    if (files.length > 1 && !props.multiple) {
      setProblem(t("files.oneOnly"));
      return;
    }
    const wrong = files.find((f) => !accepts(props.accept, f));
    if (wrong) {
      setProblem(t("files.wrongKind", { name: wrong.name, kinds: kindNames(props.accept) }));
      return;
    }
    setProblem("");
    // Show the dropped file's name in the box, as the browser does for a chosen one.
    try {
      box.files = list;
    } catch {
      // Not every browser lets a page set it; the page still gets the file below.
    }
    // The page's handlers read only `target.files` and may clear `target.value`.
    const target = { files: list, value: box.value, name: box.name };
    onChange?.({ target, currentTarget: target } as unknown as ChangeEvent<HTMLInputElement>);
    if (target.value === "") box.value = "";
  };

  return (
    <span
      className={`drop-zone compact${dragging ? " dragging" : ""}${off ? " off" : ""}`}
      onDragEnter={over}
      onDragOver={over}
      onDragLeave={() => setDragging(false)}
      onDrop={drop}
    >
      {/* Drawn by CSS from data-hint, so the hint is not read out as part of the field's name. */}
      <span className="drop-hint muted" aria-hidden="true" data-hint={t(props.multiple ? "files.dropMany" : "files.dropOne")} />
      <input
        ref={input}
        type="file"
        className={className}
        onChange={(e) => {
          setProblem("");
          onChange?.(e);
        }}
        {...props}
      />
      {problem && (
        <span className="form-error" role="alert">
          {problem}
        </span>
      )}
    </span>
  );
}

/**
 * A file dropped anywhere outside a drop box would make the browser open it in place of the
 * ERP and lose what was typed on the page; this stops that. Text dragged within a page is
 * not affected.
 */
export function stopStrayFileDrops(target: Window = window) {
  const stop = (event: globalThis.DragEvent) => {
    // A drop box on the page has already taken it.
    if (event.defaultPrevented) return;
    if (event.dataTransfer && Array.from(event.dataTransfer.types).includes("Files")) {
      event.preventDefault();
      if (event.type === "dragover") event.dataTransfer.dropEffect = "none";
    }
  };
  target.addEventListener("dragover", stop);
  target.addEventListener("drop", stop);
}
