# TaskForge — Yerel Görev ve Not Düzenleyici Ajan

Doğal dildeki görev isteklerini Claude ile anlayıp yerel `data/tasks.json` dosyasında işleyen ajan.
Araç çağrıları şemayla doğrulanır; hatalarda ajan kendini düzeltir; her çalışma raporlanır.

## Kurulum

```bash
uv sync
export ANTHROPIC_API_KEY=...   # kendi terminalinde tanımla
```

## Kullanım

```bash
uv run taskforge "yarın için yüksek öncelikli rapor görevi ekle"
uv run taskforge "açık görevleri listele"
uv run taskforge "1 numaralı görevi tamamla" --max-retries 2
```

Çıkış kodları: `0` başarılı, `1` başarısız (`failed`, `error`, `refusal`, `max_tokens`, `max_turns`), `2` kimlik bilgisi yok.

## Mimari

```
cli.py      → istek al, rapor yaz, trace.jsonl'e ekle
agent.py    → Claude döngüsü, deneme sayacı, final doğrulama
tools.py    → add_task, list_tasks, complete_task + JSON şemaları
schemas.py  → Task, TaskFile, AgentResult (Pydantic)
storage.py  → tasks.json oku/yaz (atomik), yol sınırı
report.py   → okunabilir rapor + JSONL iz kaydı
```

## Görev şeması

| Alan       | Kural                              |
|------------|------------------------------------|
| `id`       | ≥ 1, kod üretir, tekil             |
| `title`    | 1–200 karakter                     |
| `priority` | `low` / `medium` / `high`          |
| `due`      | `YYYY-MM-DD` veya boş              |
| `status`   | `open` / `done`                    |

## Hata yönetimi

**Kurtarılabilir** (modele `is_error` ile döner, her biri 1 deneme sayılır):
- araç girdisi şemaya uymuyor
- işlem yapılamıyor (bilinmeyen id, zaten tamamlanmış görev)
- final yanıt `AgentResult` şemasına uymuyor

Deneme sayısı `--max-retries` değerini (varsayılan 3) aşarsa çalışma `failed` ile durur.

**Ölümcül** (modele sorulmaz, `error` ile durur):
- bozuk `tasks.json`
- izinli klasör (`data/`) dışında dosya yolu veya dışarıyı gösteren symlink
- Claude API hatası

## Model

- `claude-opus-5-5`, effort `medium`
- Araçlar `strict: true`; final yanıt `output_config.format` ile JSON şemasına bağlı
- Sunucu tarafı fallback açık (`fallbacks="default"`): model güvenlik nedeniyle reddederse istek başka modelde tekrarlanır

## Test

```bash
uv run pytest
```

Ajan testleri sahte istemci kullanır; ağ ve API anahtarı gerekmez.
