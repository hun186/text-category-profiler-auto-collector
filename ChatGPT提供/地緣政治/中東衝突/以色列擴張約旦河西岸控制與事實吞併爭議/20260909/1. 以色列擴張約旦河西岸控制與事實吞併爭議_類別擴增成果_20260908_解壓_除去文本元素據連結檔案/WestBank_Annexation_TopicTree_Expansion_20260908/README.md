# 成果包 README

目標類別：以色列擴張約旦河西岸控制與事實吞併爭議

本成果依 `2-0.綜合.任務指示.ChatGPT新增類別_語意前綴與目標類別備註版_20260901_關係方向修正版(3).md` 的混合式類別圖、語意前綴、Source–Relation–Target、A/B1/B2 與打包規則執行。

## 核心結果

- 正式核心 label：`IL West Bank Control Expansion And De Facto Annexation`。
- 新增正式邊：9 條。
- 新增必要中間節點：3（1 個 IL-PS 領土／主權層＋2 個政策機制群組）。
- 新增底層細緻類別：4。
- 結構型交叉父類別：1。
- 檢索型主題包含／橋接邊：0（重要候選經檢查後均未採用）。
- 非階層語意邊：0（未創造未定義 relation vocabulary）。
- 捷徑檢查：0 個新增捷徑。
- 循環檢查：0 個循環。

## 訓練資料

- A 類：40。
- B1：16。
- B2：8。
- 共 4 個底層類別 × 中文／English 兩種語言。
- 每個「底層類別 × 語言」目前為 A=5、B1=2、B2=1，即 A+B1=7；距離 100 個單篇直接來源尚缺 93。

這是一個**已完成分類結構與來源核驗規則、並建立高精度種子資料的可交付成果包**，但尚未達到任務理想的每類每語言 A=100 或實務 A+B1≥100。缺額已逐類別、逐語言寫入 `資料統計表.csv`。沒有把 B1/B2 冒充 A，也沒有用大量近似 Bing query 掩蓋缺額。

A 類均保留公開直接來源 URL 與本次重新撰寫的分類資訊；本包不重製受著作權保護的新聞／報告全文，因此「成功取得正文數／正文總字數」在統計中為 0。B1 保留後續正文核驗入口；B2 僅作最後備援候選池。

## 主要檔案

- `新增邊.csv`：本輪可直接併入既有類別圖的新增邊。
- `未採用候選邊.csv`：重要但經捷徑、語意或分類維度檢查後未採用的候選。
- `分類設計說明.md`、`新增邊檢核報告.md`：命名、主要分類軸、語意錨點、交叉父類別與圖檢核。
- `中文類別子圖.md/.png`、`英文類別子圖.md/.png`：同構子圖。
- `training_data/`：依 `#T#[正式類別 label]` 分目錄保存 A/B1/B2 TXT。
- `來源清單.csv`、`B1單篇直接來源候選清單.csv`、`B1後續核驗_轉換狀態紀錄.csv`、`資料統計表.csv`：來源與後續自動化所需結構化資料。
- 失敗／待核驗／剔除／重複來源紀錄：保留品質稽核軌跡。

## 完整檔案清單

- `B1單篇直接來源候選清單.csv`
- `B1後續核驗_轉換狀態紀錄.csv`
- `taxonomy_config.json`
- `training_data/#T#[IL West Bank Control Expansion And De Facto Annexation-Civilian Governance And Administrative Transfer]/011_以安全内阁批准多项决定 加强控制约旦河西岸.txt`
- `training_data/#T#[IL West Bank Control Expansion And De Facto Annexation-Civilian Governance And Administrative Transfer]/012_古特雷斯对约旦河西岸局势发展侵蚀两国方案表达关切.txt`
- `training_data/#T#[IL West Bank Control Expansion And De Facto Annexation-Civilian Governance And Administrative Transfer]/013_人权高专：以色列扩大对西岸控制公然侵犯巴勒斯坦人民自决权.txt`
- `training_data/#T#[IL West Bank Control Expansion And De Facto Annexation-Civilian Governance And Administrative Transfer]/014_以称获得约旦河西岸希伯伦的规划及建设管辖权.txt`
- `training_data/#T#[IL West Bank Control Expansion And De Facto Annexation-Civilian Governance And Administrative Transfer]/015_〖以巴战争〗以色列彻底吞并约旦河西岸？ 治理权交亲定居者公务员.txt`
- `training_data/#T#[IL West Bank Control Expansion And De Facto Annexation-Civilian Governance And Administrative Transfer]/031_IDF transfers powers in occupied West Bank to pro-settler civil servants.txt`
- `training_data/#T#[IL West Bank Control Expansion And De Facto Annexation-Civilian Governance And Administrative Transfer]/032_Report of the Secretary-General_ Israeli settlements in the Occupied Palestinian Territory.txt`
- `training_data/#T#[IL West Bank Control Expansion And De Facto Annexation-Civilian Governance And Administrative Transfer]/033_Report of the Independent International Commission of Inquiry (A_80_337) — land and housin.txt`
- `training_data/#T#[IL West Bank Control Expansion And De Facto Annexation-Civilian Governance And Administrative Transfer]/034_Israel’s settlement expansion is alarming and flies in face of international law - OHCHR.txt`
- `training_data/#T#[IL West Bank Control Expansion And De Facto Annexation-Civilian Governance And Administrative Transfer]/035_Israel's security cabinet approves measures to strengthen control over the West Bank.txt`
- `training_data/#T#[IL West Bank Control Expansion And De Facto Annexation-Civilian Governance And Administrative Transfer]/045_以色列批准多项措施加强对约旦河西岸控制意图何在.txt`
- `training_data/#T#[IL West Bank Control Expansion And De Facto Annexation-Civilian Governance And Administrative Transfer]/046_胡毓堃：从事实占领到法理吞并：以色列正在约旦河西岸“肢解”两国方案.txt`
- `training_data/#T#[IL West Bank Control Expansion And De Facto Annexation-Civilian Governance And Administrative Transfer]/053_Israel expands powers in occupied West Bank.txt`
- `training_data/#T#[IL West Bank Control Expansion And De Facto Annexation-Civilian Governance And Administrative Transfer]/054_Netanyahu's West Bank plan_ annexation by law.txt`
- `training_data/#T#[IL West Bank Control Expansion And De Facto Annexation-Civilian Governance And Administrative Transfer]/061_公開新聞索引：約旦河西岸 行政權力 移交 文職 治理 民政局 以色列 2025 2026.txt`
- `training_data/#T#[IL West Bank Control Expansion And De Facto Annexation-Civilian Governance And Administrative Transfer]/062_Public news index_ West Bank civilian governance administrative transfer Civil Administrat.txt`
- `training_data/#T#[IL West Bank Control Expansion And De Facto Annexation-Land Registration Planning And Territorial Consolidation]/006_以色列批准西岸土地登記 巴勒斯坦斥為實質併吞.txt`
- `training_data/#T#[IL West Bank Control Expansion And De Facto Annexation-Land Registration Planning And Territorial Consolidation]/007_以色列批准在约旦河西岸启动新土地登记 巴方坚决反对.txt`
- `training_data/#T#[IL West Bank Control Expansion And De Facto Annexation-Land Registration Planning And Territorial Consolidation]/008_以色列批准在“E1区”新建3401套定居点住房.txt`
- `training_data/#T#[IL West Bank Control Expansion And De Facto Annexation-Land Registration Planning And Territorial Consolidation]/009_以色列政府推进“E1区”定居点建设项目招标.txt`
- `training_data/#T#[IL West Bank Control Expansion And De Facto Annexation-Land Registration Planning And Territorial Consolidation]/010_中东战地手记丨约旦河西岸荒原上的扩张与挣扎.txt`
- `training_data/#T#[IL West Bank Control Expansion And De Facto Annexation-Land Registration Planning And Territorial Consolidation]/026_Israeli cabinet approves West Bank land registration, Palestinians condemn 'de-facto annex.txt`
- `training_data/#T#[IL West Bank Control Expansion And De Facto Annexation-Land Registration Planning And Territorial Consolidation]/027_Humanitarian Situation Update #305 _ West Bank.txt`
- `training_data/#T#[IL West Bank Control Expansion And De Facto Annexation-Land Registration Planning And Territorial Consolidation]/028_Humanitarian Situation Update #354 _ West Bank.txt`
- `training_data/#T#[IL West Bank Control Expansion And De Facto Annexation-Land Registration Planning And Territorial Consolidation]/029_Statement by the High Representative on Israel’s E1 West Bank settlement plan.txt`
- `training_data/#T#[IL West Bank Control Expansion And De Facto Annexation-Land Registration Planning And Territorial Consolidation]/030_Secretary-General warns settlement plan in E1 area of the occupied West Bank threatens two-State solution.txt`
- `training_data/#T#[IL West Bank Control Expansion And De Facto Annexation-Land Registration Planning And Territorial Consolidation]/043_以色列約旦河西岸E1定居點計劃是什麼？為何威脅到巴勒斯坦建國？.txt`
- `training_data/#T#[IL West Bank Control Expansion And De Facto Annexation-Land Registration Planning And Territorial Consolidation]/044_以宣布强推“E1区”定居点计划 遭多方反对.txt`
- `training_data/#T#[IL West Bank Control Expansion And De Facto Annexation-Land Registration Planning And Territorial Consolidation]/051_E1 Settlement Map_ Location, Impact on the West Bank.txt`
- `training_data/#T#[IL West Bank Control Expansion And De Facto Annexation-Land Registration Planning And Territorial Consolidation]/052_Statement by the High Representative on Israel’s E1 West Bank settlement plan (2026 tender.txt`
- `training_data/#T#[IL West Bank Control Expansion And De Facto Annexation-Land Registration Planning And Territorial Consolidation]/059_公開新聞索引：約旦河西岸 土地登記 E1 規劃 領土 連續性 以色列 2025 2026.txt`
- `training_data/#T#[IL West Bank Control Expansion And De Facto Annexation-Land Registration Planning And Territorial Consolidation]/060_Public news index_ West Bank land registration E1 planning territorial contiguity Israel 2.txt`
- `training_data/#T#[IL West Bank Control Expansion And De Facto Annexation-Settlement Expansion And Outpost Legalization]/001_以色列政府批准在约旦河西岸新建22个定居点.txt`
- `training_data/#T#[IL West Bank Control Expansion And De Facto Annexation-Settlement Expansion And Outpost Legalization]/002_以色列：約旦河西岸增建22個屯墾區.txt`
- `training_data/#T#[IL West Bank Control Expansion And De Facto Annexation-Settlement Expansion And Outpost Legalization]/003_以色列大力修建猶太定居點 徹底破壞巴勒斯坦建國夢？.txt`
- `training_data/#T#[IL West Bank Control Expansion And De Facto Annexation-Settlement Expansion And Outpost Legalization]/004_聯合國報告：以色列定居點擴張導致約旦河西岸大規模流離失所.txt`
- `training_data/#T#[IL West Bank Control Expansion And De Facto Annexation-Settlement Expansion And Outpost Legalization]/005_迫于美方施压？以总理下令拆除部分定居点前哨.txt`
- `training_data/#T#[IL West Bank Control Expansion And De Facto Annexation-Settlement Expansion And Outpost Legalization]/021_How two Israeli brothers are driving a West Bank settler land grab.txt`
- `training_data/#T#[IL West Bank Control Expansion And De Facto Annexation-Settlement Expansion And Outpost Legalization]/022_2025 Report on Israeli settlements in the occupied West Bank, including East Jerusalem.txt`
- `training_data/#T#[IL West Bank Control Expansion And De Facto Annexation-Settlement Expansion And Outpost Legalization]/023_Summary of a Year of Terror, Expulsion, and Annexation_ 2025 in the Settlements.txt`
- `training_data/#T#[IL West Bank Control Expansion And De Facto Annexation-Settlement Expansion And Outpost Legalization]/024_Israel’s settlement expansion drives mass displacement in West Bank – OHCHR Report.txt`
- `training_data/#T#[IL West Bank Control Expansion And De Facto Annexation-Settlement Expansion And Outpost Legalization]/025_Israel's outpost approvals boost settlers, deepen conflict.txt`
- `training_data/#T#[IL West Bank Control Expansion And De Facto Annexation-Settlement Expansion And Outpost Legalization]/041_[新闻直播间]关注巴以局势·以色列媒体披露 以内阁批准在约旦河西岸新建22个定居点.txt`
- `training_data/#T#[IL West Bank Control Expansion And De Facto Annexation-Settlement Expansion And Outpost Legalization]/042_以色列政府批准预算计划 推进约旦河西岸犹太人定居点建设.txt`
- `training_data/#T#[IL West Bank Control Expansion And De Facto Annexation-Settlement Expansion And Outpost Legalization]/049_Israel to allocate $338 million for West Bank settlement expansion, rights group says.txt`
- `training_data/#T#[IL West Bank Control Expansion And De Facto Annexation-Settlement Expansion And Outpost Legalization]/050_Israel's Netanyahu orders removal of West Bank settler outposts, sources say.txt`
- `training_data/#T#[IL West Bank Control Expansion And De Facto Annexation-Settlement Expansion And Outpost Legalization]/057_公開新聞索引：約旦河西岸 定居點 擴張 前哨站 合法化 以色列 2025 2026.txt`
- `training_data/#T#[IL West Bank Control Expansion And De Facto Annexation-Settlement Expansion And Outpost Legalization]/058_Public news index_ West Bank settlement expansion outpost legalization Israel 2025 2026.txt`
- `training_data/#T#[IL West Bank Control Expansion And De Facto Annexation-Sovereignty Legislation And Legal Integration]/016_無視加薩人道危機 以色列通過「併吞西岸」動議.txt`
- `training_data/#T#[IL West Bank Control Expansion And De Facto Annexation-Sovereignty Legislation And Legal Integration]/017_多国谴责以色列议会呼吁在约旦河西岸实施所谓“主权”动议.txt`
- `training_data/#T#[IL West Bank Control Expansion And De Facto Annexation-Sovereignty Legislation And Legal Integration]/018_以色列议会通过动议 支持以对约旦河西岸实施主权.txt`
- `training_data/#T#[IL West Bank Control Expansion And De Facto Annexation-Sovereignty Legislation And Legal Integration]/019_以议会初步通过约旦河西岸主权法案.txt`
- `training_data/#T#[IL West Bank Control Expansion And De Facto Annexation-Sovereignty Legislation And Legal Integration]/020_美国务卿访问以色列 多方谴责以色列“试图吞并约旦河西岸”.txt`
- `training_data/#T#[IL West Bank Control Expansion And De Facto Annexation-Sovereignty Legislation And Legal Integration]/036_By majority of 71 MKs, Knesset Plenum votes in favor of declaration calling to apply sover.txt`
- `training_data/#T#[IL West Bank Control Expansion And De Facto Annexation-Sovereignty Legislation And Legal Integration]/037_Two bills approved in preliminary reading—one for application of sovereignty to Judea and .txt`
- `training_data/#T#[IL West Bank Control Expansion And De Facto Annexation-Sovereignty Legislation And Legal Integration]/038_Approved in first reading_ The term “West Bank_ to be replaced with the term “Judea and Sa.txt`
- `training_data/#T#[IL West Bank Control Expansion And De Facto Annexation-Sovereignty Legislation And Legal Integration]/039_Constitution Committee approves for final readings bill to eliminate use of _West Bank_ as.txt`
- `training_data/#T#[IL West Bank Control Expansion And De Facto Annexation-Sovereignty Legislation And Legal Integration]/040_Palestinians decry Israeli push for control over ancient West Bank sites.txt`
- `training_data/#T#[IL West Bank Control Expansion And De Facto Annexation-Sovereignty Legislation And Legal Integration]/047_[正午国防军事]关注巴以局势 以议会动议呼吁对约旦河西岸“行使主权”.txt`
- `training_data/#T#[IL West Bank Control Expansion And De Facto Annexation-Sovereignty Legislation And Legal Integration]/048_以议会初步通过约旦河西岸主权法案_界面新闻 · 快讯.txt`
- `training_data/#T#[IL West Bank Control Expansion And De Facto Annexation-Sovereignty Legislation And Legal Integration]/055_Constitution Committee discusses referendum bill; National Security Council and Defense Mi.txt`
- `training_data/#T#[IL West Bank Control Expansion And De Facto Annexation-Sovereignty Legislation And Legal Integration]/056_Minister Smotrich to Judea and Samaria Subcommittee_ make the decision to apply sovereignt.txt`
- `training_data/#T#[IL West Bank Control Expansion And De Facto Annexation-Sovereignty Legislation And Legal Integration]/063_公開新聞索引：約旦河西岸 主權 法案 以色列議會 法律 管轄 2025 2026.txt`
- `training_data/#T#[IL West Bank Control Expansion And De Facto Annexation-Sovereignty Legislation And Legal Integration]/064_Public news index_ West Bank sovereignty bill Knesset law jurisdiction administration 2025.txt`
- `中文類別子圖.md`
- `中文類別子圖.png`
- `來源清單.csv`
- `分類設計說明.md`
- `因分類不符而剔除的候選來源紀錄.csv`
- `待核驗來源紀錄.csv`
- `新增邊.csv`
- `新增邊檢核報告.md`
- `未採用候選邊.csv`
- `正文抓取失敗或受限來源紀錄.csv`
- `英文類別子圖.md`
- `英文類別子圖.png`
- `訓練資料品質與蒐集說明.md`
- `資料統計表.csv`
- `重複或近似重複來源剔除紀錄.csv`

`taxonomy_config.json` 是產製過程的機器可讀一致性設定，保留以利後續自動化重跑。
