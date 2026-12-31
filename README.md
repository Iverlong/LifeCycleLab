# LifeCycleLab

**企业多产品生命周期建模与独立验证**　·　[v0.3.0](https://github.com/Iverlong/LifeCycleLab/releases/tag/v0.3.0)　·　Python 3.12

一项原料写进了配方表，它的上游排放也进入计算了吗？两项假设各自变化时结论都成立，一起变化呢？**Verifier V2** 从已有生命周期模型、清单和原始证据中核查这些问题，把可复现的矛盾、待核疑点和资料缺口交给建模者复查。

验证器在本地运行，无需大模型 API 或天工 CLI。已有企业目录、还没有模型时，可用仓库中的 **K2b** 为支持的食品饮料工艺建立厂门模型并检验企业资源约束。

[快速运行](#快速运行) · [读懂结果](#读懂结果) · [接入企业台账](#接入企业台账) · [架构与验证](#架构与验证) · [适用边界](#适用边界)

## 选择入口

| 我手头有什么 | 从这里开始 | 需要天工 CLI |
| --- | --- | --- |
| 已有可复算模型，想定位错误或核实证据 | [Verifier V2](verifier/README.md) · [合成算例](examples/replay) | 否 |
| 旧格式的已封存企业台账 | [格式兼容层](compatibility/README.md) · [示例台账](examples/legacy) | 否 |
| 企业目录，想生成饮品或乳品模型 | [K2b 建模](#快速运行) · [示例台账](examples/demo) | 是 |

[查看本版变化](CHANGELOG.md)。三条入口可以分别使用。验证器只读已有交付，接入新格式需要显式字段映射。它不会自动替换原模型，也不会给出 L2 或 L3 评分。

## V2 如何检查交付物

| 问题 | 检查方法 | 需要建模者确认 |
| --- | --- | --- |
| 清单有投入，计算里有对应过程吗？ | [追踪物料路径](verifier/v2/inventory.py)，核对数量、单位和净影响 | 该投入是否已合并计入另一个过程 |
| 摘录是否漏掉同一张表里的用量？ | [对齐原件](verifier/v2/alignment.py)，在获准的 PDF 页内定位摘录和附近的物理量 | 其他数字是追加工序、互斥方案还是小计 |
| 两项参数一起变化会改变判断吗？ | [重建联合工况](verifier/v2/hybrid.py)，另列[条件筛查](verifier/v2/screen.py) | 两项变动能否同时发生，是否存在交互作用 |

程序按问题归并反馈，默认给出最多 8 条，所有可证矛盾都保留。完整检查记录另存，便于追查未入选的疑点。建模者可以补证、修订、反驳或保留未知，再对新版模型复算。

## 一个可以复现的问题

一瓶 550 mL 纯净水，应该先核实瓶重，还是先核实生产电耗？

在[合成示例](examples/demo)中，纯净水的基准结果约为 **0.0862 kg CO₂e/瓶**，不同工况覆盖 **0.0448–0.1821 kg CO₂e/瓶**。最大贡献项会随假设改变。打开 `requests.csv` 就能看到下一步可核实的资料，包括同批次瓶身称量、包装清单和生产工单。

这些数字只描述示例设定。区间取自有限工况，不代表市场分布或统计置信区间。

## 快速运行

### 1. 安装与检查

以下示例使用 PowerShell。验证器只需 Python 3.12 和项目依赖。检查本地 PDF 时还需要 `pdftotext`。只有运行 K2b 建模示例才需要 Node.js 24 和 npm。

```powershell
git clone --branch v0.3.0 https://github.com/Iverlong/LifeCycleLab.git
cd LifeCycleLab
py -3.12 -m venv .venv
$py = ".\.venv\Scripts\python.exe"
$env:PYTHONUTF8 = "1"
& $py -m pip install -r requirements.txt
& $py -B -m unittest discover -s verifier -t .
```

### 2. 先用验证器找一个错误

以下命令只需要上一步的 Python 环境。合成样例给出两份相同的计算矩阵，其中一份把求解结果从 7.5 改成了 8。

```powershell
& $py -B -m verifier.v2 examples/replay --map verifier/examples/replay.json --out local/replay-v2
Get-Content local/replay-v2/feedback.json -Raw -Encoding UTF8 | ConvertFrom-Json | Select-Object -ExpandProperty findings
```

预期看到 `proven_error: 2` 和 `unknown: 1`。同一个错误导致两处不一致，分别是求解结果与矩阵、求解结果与汇总表。缺少核实实际产品工艺的材料，因此语义范围标为未知。再次运行时换一个全新的输出目录。

如只需验证已有交付，可直接阅读[字段映射与反馈说明](verifier/README.md)。旧调用 `python -m verifier` 仍保留 V1 输出格式。

### 3. 配置建模环境

默认单元测试跳过原生求解器集成测试。完整运行还需要 [TianGong LCA CLI](https://github.com/tiangong-lca/cli) **0.4.7** 的本地计算适配器。若已有该版本，将 `TIANGONG_CLI_PACKAGE` 指向含有 `package.json` 和 `dist` 的包目录即可。新安装可用以下命令。

```powershell
npm install --prefix .tools --no-save "@tiangong-lca/cli@0.4.7"
$env:TIANGONG_CLI_PACKAGE = (Resolve-Path ".tools/node_modules/@tiangong-lca/cli").Path
$env:CHECK_NATIVE = "1"
& $py -B -m unittest discover -s validation -p "test_*.py"
```

依赖安装完成后，示例的计算过程离线运行，无需 API 密钥。当前程序直接使用该版本的本地适配器，升级 CLI 后需重新验证兼容性。

### 4. 从合成台账运行到独立复算

```powershell
& $py -B lab.py freeze v020 --reason demo
& $py -B lab.py probe sample --workspace examples/demo --lock v020
& $py -B lab.py run sample --workspace examples/demo --lock v020
& $py -B lab.py verify sample --deep
& $py -B validation/check_delivery.py sample
& $py -B validation/check_extensions.py sample
```

| 阶段 | 在做什么 | 检查点 |
| --- | --- | --- |
| `freeze` | 保存当前源码、背景数据、依赖版本和摘要 | `releases/v020/lock.json` |
| `probe` | 在计算前检查目录、引用权限、工艺匹配与总表 | 示例为 `accepted`，3 行均可建模 |
| `run` | 生成清单、求解工况、扰动参数、检查企业约束 | `runs/sample/seal.json` |
| `verify --deep` | 核对封存摘要，回放活动量、原生结果及约束 | 90 个工况，8,370 次参数重算 |
| `check_delivery.py` | 从交付文件独立复算，不导入生产模型实现 | 3 条目录、90 个模型、0 个排除项 |

**重复运行**　冻结名和预检名只创建一次。若计算中断，输入、代码和运行环境未变时直接重试原 `run` 命令。新的实验换一个运行名，源码或环境改变时也要换冻结名。不要覆盖旧档。

### 5. 可选的完整测试

```powershell
$env:CHECK_NATIVE = "1"
& $py -B -m unittest discover -s validation
& $py -B -m unittest discover -s verifier -t .
& $py -B -m unittest discover -s compatibility
```

测试覆盖 129 项建模与扩展检查、47 项验证器检查和 8 项格式兼容检查。合成测试验证程序行为，跨行业效果仍需独立样本检验。

## 读懂结果

先打开 `runs/sample/results/` 中的两张表，按原号关联产品和补证建议。需要复查单一结论时，再深入工况和求解文件。

| 文件 | 回答的问题 |
| --- | --- |
| `products.csv` | 哪些产品可以建模？按件、升还是千克报告？哪些产品仍有缺口？ |
| `requests.csv` | 哪个参数最值得补证？应该查什么资料？ |
| `scenarios.csv` | 哪一组工艺或包装条件产生了这个结果？ |
| `ablation.csv` | 删除一组技术后，企业约束还能满足吗？哪些下限依赖当前假设？ |
| `summary.json` | 如何用程序读取本次运行摘要？ |

`delivery/` 保存模型、方法说明与原生求解结果，`journal.json` 记录运行决策。企业约束求解寻找能同时满足各项条件的**非负产量组合**。即使有解，也可能存在多种组合。不能将不同解中的单项极值相加，或将可行组合解释为实际销量。

## 接入企业台账

沿用企业建档阶段的三文件接口。预先整理好企业背景、产品目录和共享证据，按[示例目录](examples/demo)准备授权工作区。可以由人工或上游智能体辅助建档。本仓库从结构化台账开始，运行时无需调用大模型。

| 输入 | 关键内容 |
| --- | --- |
| [enterprise-context.yaml](examples/demo/enterprise-context.yaml) | 企业标识、参考年度、资料截止日，可选的产量和资源总表 |
| [catalog.csv](examples/demo/catalog.csv) | 唯一产品编号、名称、类别、规格、年度依据及来源编号 |
| [evidence/shared-evidence-index.yaml](examples/demo/evidence/shared-evidence-index.yaml) | 与目录对应的来源、发布日期、原文位置和实际获准的使用权限 |

建议把真实工作区放在仓库之外。使用同一份冻结软件切换工作区，即可检验跨企业迁移时发生了什么。

```powershell
$case = "..\my-workspace"
& $py -B lab.py probe case01 --workspace $case --lock v020 --adapter auto
# 先核对预检结果，尤其是未识别、证据不足和冲突的记录
& $py -B lab.py run case01 --workspace $case --lock v020 --adapter auto
& $py -B lab.py verify case01 --deep
```

`--adapter` 可选 `auto`、`beverage`、`dairy`、`food`。如要用补充证据，两条输入命令必须指定同一份 `--annex` 文件。补件的合成示例见 [test_io.py](validation/test_io.py)。示例中的授权只适用于虚构记录，请按真实来源的许可填写。

## 架构与验证

```mermaid
flowchart LR
    A[企业台账] --> B[输入检查与工艺匹配]
    B --> C[活动量与物料平衡]
    D[背景因子及来源] --> C
    C --> E[天工离线求解]
    C --> F[参数扰动与企业联合约束]
    E --> G[独立复算与补证清单]
    F --> G
    G -. 下一轮补证 .-> A
```

- [core](core) 处理单位、依赖关系、共享参数、反例和约束求解。
- [industries](industries) 识别饮品和乳品工艺，建立配方、包装及公用工程模型。
- [datasets](datasets/background.json) 收录 28 个背景因子与 59 条来源或方法记录，包含适用范围和迁移限制。
- [runtime](runtime) 负责台账读取、离线求解、运行留痕与结果封存。
- [extensions](extensions) 提供交付后的补充分析，包括消融、组合约束冲突、配对比较及温区敏感性。
- [validation](validation) 提供合成测试及交付复算工具。外部 L2、L3 评审流程独立于本仓库。

## 适用边界

**v0.3.0** 新增 Verifier 2.0.0，保留原 K2b 生产快照。原样检出后，`freeze` 的 `signatures.entire` 应为 `78fb7d4f60a81a891d649f0a21ac7c5df3cb800b4136a5c0ac09c8ebc97b86cb`。该摘要涵盖生产代码和背景数据，不含独立验证器、扩展、兼容层、运行环境、测试或文档。

内置模型覆盖常见饮品和乳品工艺，其他行业的适用性有待验证。工况数量不能代表独立产品数。计算通过只能说明所给输入与计算链条相符，不能证明工艺归类、采购因子或企业披露符合现场实际。

- 缺少同年、同范围的总表时，保留产品层结果。年度产量未知时，请勿按目录行数外推企业排放。
- 有可比的企业总表时，K2b 能在参数变动后复算企业约束，并区分固定偏差与重新求得的最小偏差。可行性依赖当前假设，尤其要核对工艺归类、温区、包装和价格口径。
- 本仓库仅含合成企业样例。输入快照、运行记录和模型可能包含非公开资料，默认排除在 Git 跟踪范围外。背景资料的使用与引用需遵守对应来源条款。
- 输出供研究筛查与取证规划，不能代替经第三方核查的产品碳足迹声明。
