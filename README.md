# 本機埠號政策離線檢查工具（portctl）

**語言 / Language**：繁體中文 | [English](README.en.md)

僅使用 Python 標準庫的唯讀命令列工具，用來驗證單一明確指定的 JSON 埠號登記表、輸出 Markdown 政策摘要，以及離線比對專案識別路徑與埠號政策。工具不掃描系統、不開啟連線、不探測實際埠號占用、不寫入檔案，亦不包含或讀取任何私人設定。

## 用途與功能界線

- **支援功能**：
  - `check`：驗證指定的 JSON 登記表結構、欄位型別、埠號範圍、區段重疊與禁用衝突。
  - `render`：將已驗證的登記表輸出為去敏的 Markdown 政策摘要（區段、禁用、已登記、保留、已除役埠號）。
  - `guard PORT --path /group/project [--json]`：依登記表進行靜態政策判定，回傳允許（`allow`）或拒絕（`deny`）與原因代碼。
- **不涵蓋範圍（界線）**：
  - **靜態檢查不等於實際埠可用**：成功的 `check` 與 `render` 輸出，以及 `guard` 的允許或拒絕結果均會標示 `availability=unknown`（JSON 為 `"availability": "unknown"`；`--help`、`-h` 與錯誤輸出不含此欄），代表工具僅比對靜態登記政策，**無法也絕不保證**該埠號在作業系統上實際空閒、可監聽或無其他程序占用。
  - 不讀取預設路徑、不自動搜尋設定檔、不展開 `~` 家目錄、不載入任何外部參照（`exceptions` 必須為空）。
  - 不驗證呼叫者身分、不讀取實際專案目錄、不掃描網路或程序、不啟動服務、不修改登記表。

## 相容環境

- **已驗證組合**：macOS 搭配 Python 3.15.2。
- **系統需求**：需支援 POSIX 目錄描述符（`dir_fd`）與禁止跟隨符號連結（`O_NOFOLLOW`）之作業系統，以及 Python 3 標準庫（無第三方套件相依）。
- **未實測項目**：其他作業系統（包含 Windows、Linux）與其他 Python 版本尚未實測。

## 專案結構

```text
port-registry-check/
├── tools/
│   └── portctl.py          # Python 標準庫唯讀 CLI 主程式
├── tests/
│   └── test_portctl.py     # 離線合成案例單元測試
├── example.json            # 合成埠號登記表範例
├── README.md               # 繁體中文說明文件
├── README.en.md            # English documentation
└── LICENSE                 # MIT 授權條款
```

## 安裝與快速開始

無須安裝第三方相依套件。將原始碼解壓至可信任的本機目錄後，即可直接透過 `python3` 執行（建議加上 `-ISB` 隔離環境與避免寫入位元組碼快取）。

### 命令行語法

```sh
python3 -ISB tools/portctl.py --help
python3 -ISB tools/portctl.py --registry FILE check
python3 -ISB tools/portctl.py --registry FILE render
python3 -ISB tools/portctl.py --registry FILE guard PORT --path /group/project [--json]
```

- 僅 `--help` 或 `-h` 可單獨使用。
- 參數須嚴格依照上述順序提供；省略 `--registry`、檔名以 `-` 開頭或附加未支援旗標一律回傳 `E_USAGE`（退出碼 `2`）。

### 合成範例與預期結果

以下指令以專案內建的合成檔案 [example.json](example.json)（純離線比對用合成資料，非任何真實環境）示範操作與預期輸出：

```sh
# 1. 驗證登記表格式
python3 -ISB tools/portctl.py --registry example.json check

# 2. 輸出 Markdown 政策摘要
python3 -ISB tools/portctl.py --registry example.json render

# 3. 檢查已登記且屬於子路徑的埠號（JSON 輸出）
python3 -ISB tools/portctl.py --registry example.json guard 46000 --path /sample/Alpha/sub --json

# 4. 檢查禁用清單中的埠號（純文字輸出）
python3 -ISB tools/portctl.py --registry example.json guard 46004 --path /sample/Alpha
```

對應的預期標準輸出與退出碼：

1. `check`（退出碼 `0`）：
   ```text
   valid ports=3 availability=unknown
   ```
2. `render`（退出碼 `0`）：
   ```markdown
   # Port policy

   availability=unknown

   ## 區段政策

   | 範圍 |
   | --- |
   | 46000–46004 |

   禁用 46004

   ## 已登記

   - 46000

   ## 保留

   - 46001

   ## 已除役

   - 46002
   ```
3. `guard 46000 --path /sample/Alpha/sub --json`（退出碼 `0`）：
   ```json
   {"port": 46000, "verdict": "allow", "reason": "registered", "availability": "unknown"}
   ```
4. `guard 46004 --path /sample/Alpha`（退出碼 `3`）：
   ```text
   policy=deny port=46004 reason=forbidden availability=unknown
   ```

## 登記表格式與判讀規則

### 檔案與 JSON 限制

- 須為本機普通檔案，大小上限 `1 MiB`（1,048,576 bytes），UTF-8 編碼（無 BOM）。
- `--registry` 路徑不得包含符號連結或 `..`，且不展開家目錄符號 `~`；建議在獨立目錄內使用相對檔名。
- 拒絕重複的 JSON 鍵、浮點數與非有限數字（如 `NaN`、`Infinity`）。
- 根物件僅允許以下四個必要陣列，且各陣列元素亦拒絕未列出的額外欄位：
  - `ranges`：每筆包含唯一 `key`（小寫英文字母開頭，後接小寫英數、底線或連字號，總長 1 至 40 字元）、`start`、`end` 與固定為 `"listen"` 的 `entry_kind`。閉區間不可反向或彼此重疊；區段僅用於標示未登記埠所屬範圍，不限制 `ports` 的登記位置。
  - `ports`：每筆包含唯一 `port`（1–65535 整數，不可為布林值）、固定為 `"listen"` 的 `kind`、`status`（`active`、`reserved` 或 `retired`）、非空可列印字串 `owner` 與 `project_path`，可選字串 `note`。
  - `forbidden`：每筆包含唯一 `port`，可選非空可列印字串 `reason`。若與 `ports` 中任何埠號重複，整份登記表拒收。
  - `exceptions`：必須為空陣列 `[]`（不支援例外或外部參照）。

### 路徑比對與政策判讀

- `project_path` 與 `--path` 皆為區分大小寫、逐字比對的識別絕對路徑，至少須包含兩層（例如 `/sample/Alpha`）。拒絕空段、首尾空白、反斜線、不可列印字元、單點 `.` 與雙點 `..` 段。工具不查詢檔案系統、不解析真實路徑別名。
- `guard` 的埠號參數僅接受無前導零的半形十進位整數（`1`–`65535`）。
- 當 `--path` 等於某筆 `active` 或 `reserved` 登記的 `project_path` 或其子路徑時，優先套用最深層的登記邊界；**僅該最深邊界下的 `active` 埠號回傳 `allow`（`reason=registered`）**。
- 其餘狀況一律拒絕（退出碼 `3`），對應 `reason` 如下：
  - `forbidden`：命中禁用清單
  - `retired`：埠號狀態為已除役
  - `reserved`：埠號狀態為保留
  - `different_project`：埠號已登記為 `active`，但不屬於 `--path` 所匹配的最深專案邊界
  - `unregistered_in_range`：未登記，但落於某個已定義的 `ranges` 區間內
  - `unregistered`：未登記且不在任何 `ranges` 區間內

### 退出碼一覽

| 退出碼 | 意義 |
| --- | --- |
| `0` | `--help`/`-h` 說明、`check`／`render` 成功，或 `guard` 政策允許 |
| `2` | 參數、檔案、JSON、結構驗證或程式內部錯誤。標準錯誤（`stderr`）僅輸出固定錯誤代碼與必要欄位位置（例如 `E_PORT ports[0].port`），標準輸出保持空白（即使指定 `--json` 亦不輸出判定） |
| `3` | `guard` 政策拒絕 |

## 離線測試

測試腳本僅在指定的獨立暫存目錄內建立合成登記表與邊界路徑案例（包含符號連結與未開啟的 FIFO），執行後保留於該暫存目錄供核對：

```sh
umask 077
D="$(mktemp -d)" && D="$(cd "$D" && pwd -P)" || exit 1
PY="$(command -v python3)"
env -i HOME="$D" TMPDIR="$D" XDG_CACHE_HOME="$D" "$PY" -ISB tests/test_portctl.py -v
env -i HOME="$D" TMPDIR="$D" XDG_CACHE_HOME="$D" "$PY" -ISB -O tests/test_portctl.py -v
```

## 安全注意事項與限制

- **不放私人設定與秘密**：本工具不內建任何私人專案清單或主機設定；使用時亦切勿在命令列參數或登記表欄位（如 `note`、`reason`）放入密碼、Token 或憑證，系統 Shell 歷史紀錄可能保留命令列內容。
- **不回顯敏感原文**：錯誤訊息只輸出固定錯誤碼與結構位置，不回顯輸入原文或同列標記；但 `render` 與 `check` 仍會輸出埠號、區段與筆數，對外分享輸出前請自行評估。
- **檔案系統邊界**：請只在您自己控制的本機目錄使用；工具雖會以 `O_NOFOLLOW` 與 `samestat` 防護符號連結與開檔競態，但不保證偵測硬連結、遠端網路掛載（NFS/SMB）或外部並行修改。
- **靜態政策限制**：本工具不驗證呼叫者身分，亦不檢查實際網路埠占用狀態。

## 問題排除

| 錯誤代碼（stderr） | 常見原因 | 建議處置 |
| --- | --- | --- |
| `E_USAGE` | 缺少 `--registry`、參數順序不符或傳入不支援的旗標 | 對照 `--help` 依序輸入參數 |
| `E_FILE` | 檔案不存在、非普通檔、超過 1 MiB、路徑含 `..` 或符號連結、或非 POSIX 環境 | 確認為本機普通檔且路徑不含符號連結與 `..` |
| `E_JSON` | 非有效 UTF-8、語法錯誤、含重複鍵、浮點數或 `NaN`/`Infinity` | 修正 JSON 格式並確保僅使用整數與唯一鍵名 |
| `E_SCHEMA` / `E_ARRAY` / `E_OBJECT` / `E_FIELD` | 根物件缺少必要陣列、型別錯誤或包含未定義欄位 | 確認僅含 `ranges`、`forbidden`、`exceptions`、`ports` 及規範欄位 |
| `E_PORT` / `E_PATH` / `E_KEY` / `E_RANGE` / `E_ENUM` / `E_TEXT` | 埠號超界或為布林值、路徑不足兩層或含非法字元、區段反向或鍵名不符規則 | 依據錯誤代碼後方標示的欄位位置修正對應值 |
| `E_DUPLICATE` / `E_CONFLICT` | 重複的埠號／區段鍵、區段重疊，或 `forbidden` 與 `ports` 埠號衝突 | 移除重複或衝突項目後重新 `check` |
| `E_UNSUPPORTED exceptions` | `exceptions` 陣列非空 | 將 `exceptions` 清空為 `[]` |
| `E_INTERNAL` | 執行期間發生未預期的程式內部例外（退出碼 `2`，僅依原始碼靜態核對，未注入故障實測） | 確認 Python 環境與輸入檔無異常後重試；若須回報問題，請改以最小合成範例重現，切勿分享原始私人登記資料 |

## 授權條款

本專案採用 [MIT License](LICENSE) 授權。散佈或修改副本時請保留原授權與著作權通知。
