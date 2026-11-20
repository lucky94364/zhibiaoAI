# 文件解析与 OCR 开发说明

## 1. 输入与保存

文件上传后先保存不可变原件，生成 ID、sha256、逻辑版本和相对目录。source_kind 明确为 tender 或 material。前端目录选择失败时可用多文件上传，仍保留用户可见分类。

服务器只接受清理后的相对目录，存储实际使用 ID，不将文件名拼成任意磁盘路径。首版不支持 ZIP 导入，避免目录导入阻塞闭环；导出 ZIP 在 S11 实现。

支持 PDF、PNG/JPG；DOC/DOCX 取决于转换器能力。类型不支持或损坏时返回明确错误，原件和错误记录仍保留。首版上传大小用配置限制，界面显示实际限制。

分类目录和统一混放目录走同一管线，分类依据不能只取文件名、顺序或 relative_path。参考投标成品不自动导入，用户需逐批明确输入角色。真实数据集只读保留在授权位置，使用规范见 10。

## 2. 解析管线

```text
原件登记 → 页面准备 → 原生文字/表格提取 → 质量判断
                                   ├ 可用：保存来源块
                                   └ 不足：渲染/取图 → OCR → 保存来源块
→ 页面与文件对账 → 发布解析产物
```

有文字层不代表所有内容已经覆盖：混合 PDF 的扫描附件、图片表格和证书区域可能仍需 OCR。先以真实样本确定可解释的判断规则，记录每页采用的方法和遗漏风险。

图片先检测方向与分辨率，必要时旋转/校正后 OCR；原图不改，保存原图与处理图的变换关系。水印、低清、切边、缺页及截图日期不明分别列质量问题，不能靠模型补全。局部裁剪与整图保留独立文件 ID，后续做重复视图关系，不在上传阶段仅凭相似度删图。

## 3. 接口设计

```text
DocumentParser.parse(file_ref, options) -> ParsedDocument
OCRProvider.recognize(page_image, language, options) -> OCRPage
StoragePort.put/get/open/create_download_ref
```

输出映射到 SourceBlock，不直接把某第三方 SDK 对象存数据库。OCR 至少提供文字、页/图像身份和质量问题；坐标可取得时保存。

页索引从 1 开始；印刷页码是另一个可空字段。bbox 必须注明原点、单位、页面宽高和旋转，前端按同一图像缩放，不能直接混用 PDF 点坐标和像素。

## 4. Word 转换

探测 LibreOffice；没有转换器时 capabilities.word_converter=unavailable（与 Capabilities 契约字段一致），DOC/DOCX 解析明确失败或提示先上传 PDF。

转换任务隔离工作目录，保留原件、转换 PDF、转换器版本和错误。来源定位到本次转换 PDF，页面预览也使用它，不承诺与其他软件的 Word 分页一致。

转换可后接，但公开样本为 DOC，因此真实样本扩展验收前必须完成一次受控转换及人工抽查。

实际开发数据为 DOCX，S04 需覆盖其文字、表格与转换预览。可直接读取 OOXML 段落/单元格辅助结构还原，但网页页码以冻结转换 PDF 为准。保留 native_anchor（段落/表格/行/单元格及文本范围）与转换产物身份 document_artifact_id；两套锚点不能未经匹配就互相冒用。

人工抽查必须包含表头/合并单元格、日期、编号、金额、百分号、中文符号及扫描图。若字体缺失或转换丢字导致页码/字符错误，保存警告并修复转换后再发布，不用错误预览证明定位正确。

## 5. 原文与结构

- 保存完整提取文字和页面图；摘要不能替代原文。
- 表格保留行列或可追溯行块，金额/单位/表头不能拆散到无法解释。
- 按章节、表格和长度分块，保留 file_id/page/section；重叠块记录关系，避免重复要求。
- 置信度来自引擎时保存，但不将高置信度等同于事实正确。
- 用户修订提取字段时保留原机器值；修订发布新产物版本并触发相关核验失效。
- 多页合同不能只按某一页摘要提取；正文、签章、金额、时间与验收的来源分开。完整性不能从连续编号推断，缺页由可见页码、内容衔接等线索提出待确认。

### 5.1 标注输入与定位输出

售前人工标注文件按 10 接收并离线整理金标准；应用自动批注导入不是 P0 前置条件。既有高亮、批注与业务来源分别保存，不将标注中的指令当系统提示词。

P0 原文定位：有可靠 bbox/文本坐标时网页高亮；缺坐标则跳物理页并展示真实摘录，明确“页级定位”。如果 DOCX 尚无冻结 PDF，仅能显示段落/表格原文锚点，不能伪造页码。

P1 标注导出：原生 PDF 用文字位置或原批注坐标，扫描页用校验后的 OCR 区域；一条要求可跨多页/区域，使用 quad/多框列表。输出副本标注 requirement_id 和原文摘录，附映射清单（file_id、sha256、parse_job_id、document_artifact_id、坐标系/旋转、要求 revision）。不能按模型生成的字符数估坐标。

保留原件和既有高亮，系统标注使用独立图例。没有精确位置时明确页级索引与未标注条目；严格模式报 ANNOTATION_LOCATION_UNAVAILABLE。P2 原生 DOCX 回写另行做样式/批注范围与渲染验证；不承诺任意 Word 软件分页一致。以上页码均为招标原文页，不是最终投标文件评分索引页码。

## 6. 失败和重试

逐页记录 planned/succeeded/failed。部分页失败时 file.parse_state=partial，任务记录失败及已完成产物；前端可以查看成功页，但相关不完整材料不能支撑 missing 或整项通过。

重新解析创建新 job 和新来源块。输出发布前检查文件仍是预期版本；旧来源块不删，旧结果可继续回看。

相同文件及解析配置可复用已成功产物；缓存键包含文件指纹、解析/OCR实现及配置版本。换引擎或修订规则不能错误命中旧缓存。

## 7. 真实 OCR 最小验证

使用 `../group_platform_materials_v1/samples/` 的：

1. 财务文字 PDF：能提取主体、2025 年度及模拟意见。
2. 无文字层过期证书 PDF：普通文字提取为空，真实 OCR 识别林明、所属单位及 2026-10-31。
3. 营业执照 PNG：提取主体与长期有效。
4. 补材证书 PNG：识别更新有效期，来源指向新文件。

PDF/图片是真实输入，不能只读取 expected_results.json 或同名预置字段通过此验收。OCR 未安装时记录 unavailable，真实 OCR 用例不得标 passed。

随后加入本次数据集的旋转执照、信用截图、多页合同、重复裁剪与低清图。人工转正/誊写能用于补救，但要单独记录，不能算 OCR 自动识别正确。公开演示使用脱敏或模拟副本。

## 8. 实施依据

- [pdfplumber](https://github.com/jsvine/pdfplumber)：文字与表格。
- [pypdf 文字提取边界](https://pypdf.readthedocs.io/en/stable/user/extract-text.html)：扫描件仍需 OCR。
- [pypdfium2](https://pypdfium2.readthedocs.io/en/stable/python_api.html)：渲染与线程约束，首版单 worker 顺序使用。
- [PaddleOCR](https://github.com/PaddlePaddle/PaddleOCR)：验证兼容 Python/硬件的版本并锁定。
- [LibreOffice 参数](https://help.libreoffice.org/latest/en-US/text/shared/guide/start_parameters.html)：转换 DOC/DOCX。
