# UTAU Reclist Generator

用于生成中文 CVVC 的 `Reclist.txt` 与 `oto.ini`。当前 `main` 分支提供两条路径：

- **普通生成**：纯标准库的高效启发式，适合日常和批量生成。
- **全局最优**：HiGHS MILP 路径，返回可行录音表、严格对偶下界，以及是否已证明全局最优。

旧的 2.x 版本保存在 `1.0` 分支。

> **v1.1.5 更新：** 可通过配置或 `--exclude-vc` 排除指定的 VC/VV 衔接：
> 支持按 V 名、按 C 组名或精确到一对排除；被排除项不再作为覆盖目标，也不写入
> `oto.ini`，但普通 CV 等目标仍照常生成。自动合并重复 `[VOWEL]` / `[CONSONANT]`
> 行的功能和“结尾CVR当普通CV”选项继续保留。

## 直接使用：Windows 免安装 EXE（推荐给普通用户）

到 GitHub Releases 下载 `UTAU-Reclist-Generator-v1.1.5-Windows-x64.zip`，解压整个文件夹后即可使用，
**不需要安装 Python 或联网**：

| 程序 | 用途 |
|---|---|
| `检查presamp.exe` | 双击后拖入/输入 presamp.ini，检查音素表并保留结果窗口 |
| `按配置生成.exe` | 双击后按 `生成配置.txt` 生成 Reclist.txt、oto.ini、报告；内置普通算法和 HiGHS 全局算法 |
| `生成配置.txt` | 用记事本改好保存即可；输出目录相对于配置文件所在目录 |

两个 EXE 都是单文件 Windows x64 程序。请把 `生成配置.txt` 与 EXE 放在同一目录，或把另一份配置
拖到“按配置生成.exe”上。完整操作、配置项、常见问题见
[`windows_packaging/打包版使用说明.txt`](windows_packaging/打包版使用说明.txt)（Release 包中名为
`先读我-使用说明.txt`）。

> 这些 EXE 未做代码签名，首次运行可能出现 Windows SmartScreen 提示。请仅从本仓库 Releases
> 下载；不要把“关闭杀毒软件”当作运行条件。

## 环境与安装

要求 Python 3.10+。

普通生成不需要安装任何第三方库：

```powershell
git clone https://github.com/xiaobaijunya/utau_Reclist_gen.git
cd utau_Reclist_gen
python -X utf8 generate_reclist.py --output-dir output/simplified_8
```

全局最优路径需要 HiGHS：

```powershell
python -m pip install -r requirements-optimal.txt
```

程序会优先使用项目内 `_vendor`（如果存在），否则使用已安装的 `highspy`。

## 按文本配置一键生成（推荐）

直接双击 `按配置生成.bat`。它默认读取同目录的 `生成配置.txt`；也可以在提示时输入/拖入
另一个配置文件，或把配置文件拖到批处理图标上。配置文本使用 UTF-8，支持 `#` 或 `;`
开头的注释，键名支持中文或英文。

批处理只使用 ASCII 字符和 Windows 换行定位 Python；中文提示和路径由 `run_config.py`
处理。无论生成成功还是报错，窗口都会暂停，等你看完信息后按任意键关闭。

默认配置内容示例：

```ini
[生成配置]
预设 = simplified
字数 = 8
VV模式 = novv
排列顺序 = random
算法 = normal
搜索次数 = 24
随机种子 = 20261226
结尾CVR当普通CV = false
# 可选：V:aap / C:p / aap p；逗号分隔
排除VC =
补齐开头CV = false
补齐结尾CVR = false
时间上限 = 120
线程数 = 8
显示MILP日志 = false
输出目录 = output/cli_generated
静默 = false
```

通过 `按配置生成.bat`、`按配置生成.exe` 或 `python run_config.py` 运行时，终端显示的信息
（配置摘要、算法状态、输出文件、耗时以及错误信息）会同时保存到输出目录的 `log.txt`。
每次运行都会覆盖上一次的 `log.txt`；`静默 = true` 时只记录错误。普通或全局算法使用同一份日志。

常用值：

| 配置项 | 可选值 |
|---|---|
| `预设` | `simplified` / `optimized`（简化版/优化版） |
| `字数` | 3～10 |
| `VV模式` | `vv`（逐对 VV）/ `novv`（VV 兜底） |
| `排列顺序` | `random` / `vowel` / `consonant` |
| `算法` | `normal`（普通）/ `global`（HiGHS 全局最优） |
| `结尾CVR当普通CV` | `true` = 行尾直接生成普通 CV 别名，不再生成 CV_R/CVR；`false` = 保持 CVR 结尾，默认关闭 |
| `补齐开头CV`、`补齐结尾CVR` | `true` / `false`，仅普通算法支持 |
| `时间上限`、`线程数` | 仅 `算法 = global` 使用，时间单位为秒 |
| `输出目录` | 相对配置文件所在目录，或绝对路径 |

可选高级键：`预设文件 = 路径`（自定义 presamp）、`基础表 = 路径`（仅普通算法）。
全局最优路径不支持 `补齐开头CV`、`补齐结尾CVR` 或 `基础表`，配置为 true/非空会明确报错。
`结尾CVR当普通CV = true` 与 `补齐结尾CVR = true` 互相冲突，配置会明确报错。

也可以命令行调用配置运行器：

```powershell
python -X utf8 run_config.py 生成配置.txt
python -X utf8 run_config.py D:\configs\my_config.txt
```

## 普通生成

```powershell
# 简化版，默认：不生成逐对 VV，使用 VV 兜底组，每行 8 槽位
python -X utf8 generate_reclist.py --output-dir output/simplified_8

# 优化版
python -X utf8 generate_reclist.py --preset optimized --output-dir output/optimized_8

# 生成逐对 VV（如 a ai）
python -X utf8 generate_reclist.py --vv --output-dir output/simplified_8_vv

# 先按 [VOWEL] 原始顺序整行排列，再用随机补充
python -X utf8 generate_reclist.py --order vowel --output-dir output/simplified_vowel

# 按 [CONSONANT] 顺序
python -X utf8 generate_reclist.py --order consonant --output-dir output/simplified_consonant

# 基于已有基础表补缺
python -X utf8 generate_reclist.py --base base_reclist.txt --output-dir output/from_base
```

### 全部参数

```text
--preset {simplified,optimized}  使用内置 presamp 配置，默认 simplified
--presamp PATH                   使用自定义 presamp.ini，默认不指定；与 --preset 二选一
--vv / --no-vv                   是否生成逐对 VV（如 a ai）；默认 --no-vv，不生成并加入 VV 兜底组
--length N                       每行槽位数，至少为 3；推荐 6 或 8，默认 8
--base PATH                      可选基础录音表，原样保留并只补缺失项，默认不指定
--output-dir PATH                输出目录，默认项目内 output
--order MODE                     random 乱序 / vowel 按 [VOWEL] 顺序 / consonant 按 [CONSONANT] 顺序，默认 random
--cover-start-cv                 可选：补齐全部 -CV 开头别名，默认关闭
--cover-end-cv                   可选：补齐全部非纯元音的 CV_R 结尾别名，默认关闭
--end-cvr-as-cv / --no-end-cvr-as-cv
                                 是否把行尾 CVR 当普通 CV；开启后不再生成 CV_R/CVR，默认关闭
--exclude-vc RULE                可选：不要求、也不输出指定 VC/VV 衔接；可重复或用逗号分隔
--restarts N                     独立启发式尝试次数，默认 24
--seed N                         固定随机种子，默认 20261226
--quiet                          只输出错误信息，默认关闭
-h, --help                       查看帮助
```

### 数学最优参考与生成耗时

普通生成（非静默模式）结束时会输出：

```text
数学最优参考：至少 68 行（严格下界，实际最优可能更高；当前方案多 20 行）
生成耗时：0.42 秒
```

“数学最优参考”是严格下界，不是声称一定可以达到的精确最优值。它取各项必要覆盖
单独计数得到的最大值；无基础表时会给出该参考值。

未启用可选边界补全时，核心行不含 `R`：

- 普通 CV：每行最多覆盖 `L-2` 个，需覆盖全部普通 CV；
- VC/VV 过渡：每行最多覆盖 `L-1` 个，需覆盖全部 `元音 × 过渡组`；
- 起始别名：纯元音开头各需一个行首，其余起始组各需一个行首；
- 行尾 VR：每行行尾只能提供一个元音的 VR。

启用可选边界补全后，一行可以含多个 `R` 分隔片段，因此改用片段容量计数：
`-CV` 每行最多 `floor((L+1)/2)` 个片段起点；每个非纯元音的 `CV_R` 至少需要一段
`[起点, 终点]` 两个音素，所以每行最多覆盖 `floor((L+1)/3)` 个这样的终点。
再与普通 CV、过渡、`-C` 起始、纯元音 `-V` 起始及 VR 的下界取最大值。

启用 `结尾CVR当普通CV` 后，行尾不再产出 `CV_R`，而是直接产出普通 CV，因此
普通 CV 的每行容量从 `L-2` 提高到 `L-1`（一行开头仍只能产出一个 `-CV`）。
默认关闭时，下界公式和输出都与旧版一致。

下界和分项计数写入 `report.json` 的 `mathematical_reference`。使用基础表时该字段
为 `null`，终端会说明暂无适用的严格下界。生成耗时从进入生成入口开始，计到全部
文件写出完成；全局最优路径也额外输出总耗时。

### 覆盖规则

- 默认核心覆盖包括：全部普通 CV、全部必需 VC/VV、全部 `-C` 起始辅音、全部 VR。
- **VV token** 是只在 `[VOWEL]` 出现、不在真实 `[CONSONANT]` 组出现的纯元音。
- 所有纯元音的 `-V` 开头（如 `- a`、`- ai`）始终是核心必保项，不会因为关闭逐对 VV 而省略。
- 默认 `--no-vv` 不生成 `a ai` 这类逐对衔接，而是生成 `V VV` 兜底，并输出带
  `VV=纯元音列表=0` 的 `presamp_effective.ini`。
- `--vv` 生成逐对 `V token`，并从有效 presamp 副本中移除 `VV=` 兜底行。
- 行首和行尾默认就是 R/空白边界，不需要也不应显式写边界 `_R`；VR 由行尾隐式 R 生成。
- 默认行尾的最后一个非开头音素生成 `CV_R`（CVR）。设置“结尾CVR当普通CV”（或
  `--end-cvr-as-cv`）后，行尾改为直接生成该音素的普通 `CV` 别名，`oto.ini` 中
  不再出现任何 `CV_R`；这一处理也适用于行内 `R` 后的片段结尾。VR 和 `-CV`
  仍照常生成，因此普通算法和全局算法都支持该选项。
- 可选边界补行只在需要时使用行内 `R` 分隔片段，仍不以 `R` 开头或结尾。
- 可选边界补行不再用无关的 `a` 填满每行；只写必要的 `-CV` 起点和 `CV_R` 终点，
  最后一行因此可以短于 `L`。需覆盖终点时，每段至少需要两个音素，其中前一个是
  结构上必需的起点，优先复用仍缺少的 `-CV` 目标，否则复用该终点本身，不再插入
  与覆盖无关的占位音。

### 排除指定的 VC/VV 衔接

普通算法和全局算法都支持排除指定过渡。配置文件中写 `排除VC`，命令行对应
`--exclude-vc`。规则可重复，也可以用英文逗号、中文逗号或分号分隔：

```ini
# aap 到所有 C（包括 VV 兜底组/逐对 VV）
排除VC = V:aap

# 所有 V 到 p 组
排除VC = C:p

# 只排除 aap 到 p 这一对
排除VC = aap p
```

- `V:aap`：按 `[VOWEL]` 的**首字段**选择 V 名，排除该 V 到所有 C 类别的衔接，
  包括 `VV` 兜底组，以及 `vv` 模式下以纯元音命名的类别。
- `C:p`：按 C 组名排除所有 V 到该组的衔接。`novv` 模式的兜底组写 `C:VV`；
  `vv` 模式没有 `VV` 类别，纯元音类别使用具体音素名，例如 `C:a`。
- `aap p`：只排除这一对；写到配置文件时也可以写成 `aap=p`。
- 精确规则的 V 侧同样是 `[VOWEL]` 首字段，不是任意一个 CV token。写错 V 名或
  C 组名会直接报错，并提示可用名称。

排除采用“软排除”，规则是：

- 被排除的衔接不再属于必须覆盖的 VC/VV 目标，也不计入覆盖率和数学参考下界；
- 这些衔接不会写入 `oto.ini`；
- 普通 CV、`-CV`、`CV_R`、`-C`、`VR` 仍按原规则生成，相关 token 不会一起消失；
- 为了生成普通 CV 等目标，录音行里仍然**可能**出现这个相邻组合，但它只作为行内
  副产物，不会作为被排除的 VC/VV 别名输出。因此录音行数不一定减少，减少的是
  必须寻找的衔接目标和对应的 oto 别名。

`report.json` 的 `excluded_vc` 会记录实际规则、展开后的全部 `(V, C)` 组合，以及
哪些组合仍作为行内相邻副产物出现；`required.transitions_vc_vv` 是排除后的目标数，
`required.transitions_before_exclusion` 是排除前的总数。基础表、顺序模式和
`结尾CVR当普通CV` 都可以与排除同时使用；基础表中已有的被排除衔接也只是保留录音
行，不会在 `oto.ini` 中生成对应别名。

### 重复的 [VOWEL] / [CONSONANT] 行

同一个 presamp 允许把同一组的内容拆成多行书写：多行都使用相同的第一个字段，但后面的
CV 列表不同。程序读取时会把第一个字段相同的行视为同一组，并在输出的
`presamp_effective.ini` 中**自动合并成一行**。`[VOWEL]` 和 `[CONSONANT]` 都适用。

```ini
[VOWEL]
an=an=ban,can=100
...
an=an=dan,fan=100

# presamp_effective.ini 中合并为：
an=an=ban,can,dan,fan=100
```

```ini
[CONSONANT]
b=ba,bi=0
...
b=bo,bu=0

# presamp_effective.ini 中合并为：
b=ba,bi,bo,bu=0
```

- 合并依据是每行最左边的第一个字段：`[VOWEL]` 是元音 `v`，`[CONSONANT]` 是辅音组名。
  `[VOWEL]` 的第二个显示字段和末尾音量字段不参与分组。
- 各行的 CV 列表按首次出现顺序合并并去重；合并行留在该字段第一次出现的位置，沿用该行
  的显示用元音、音量等后续字段，后面的重复行省略。原输入文件不会被修改。
- 模型中的 `vowel_tokens`、`consonant_tokens` 和 `groups` 也包含重复行贡献的全部
  CV，不再只记录该组第一行的内容。
- `排列顺序 = vowel` 仍按**原始 `[VOWEL]` 各行音素的首次出现顺序**生成；
  `排列顺序 = consonant` 仍按**原始 `[CONSONANT]` 各行音素的首次出现顺序**生成。
  后出现的重复行贡献的新音素留在原位置，不会为了合并而提前到第一次出现的组名下面。
  因此合并后的有效 presamp 适合交给 presamp 使用，而生成器自身的顺序保持不变。

### 顺序模式

- `vowel`：先严格按 `[VOWEL]` 段的原始音素顺序整行排列，从该段第一个拼音开始；所有目标音素排完后，才进入随机补充阶段。
- `consonant`：先按 `[CONSONANT]` 段各行音素的首次出现顺序排列（重复组名不改变原顺序），然后随机补充。
- `random`：不固定前缀，直接随机补充。

## 全局最优（HiGHS MILP）

```powershell
python -X utf8 generate_global_opt.py `
  --preset simplified --length 3 --vv --order random `
  --time-limit 60 --threads 8 --output-dir output/global_l3_vv
```

全局路径沿用普通路径的预设、VV、长度、顺序等参数，当前支持与限制如下：

- 仅核心覆盖；
- 无基础表；
- 无可选边界补行；
- 可将结尾 CVR 当普通 CV（`--end-cvr-as-cv` 或配置 `结尾CVR当普通CV = true`）；
- 无显式 R 的完整核心行；
- 顺序模式的前缀行固定不优化。

额外参数：

```text
--time-limit N      MILP 时间上限（秒），默认 120
--threads N         HiGHS CPU 线程数，默认 8
--milp-output       显示 HiGHS 求解日志，默认关闭
```

输出 `report.json` 中：

- `proven_optimal: true` 表示 HiGHS 返回 `kOptimal`，且可行行数等于严格对偶下界，即已证明全局最优；
- `false` 表示只得到可行方案和严格下界，仍有未闭合差距；
- `normal_rows`、`total_rows`、`rows_saved` 分别表示普通算法行数、本次 MILP 可行行数、节省行数；
- `total_dual_row_bound` 是不能突破的行数下界。

### 已证明全局最优的实测

以下均为 random 乱序、核心覆盖下，普通算法与 HiGHS 最优解：

| 配置 | 普通算法 | 全局最优 | 节省 | HiGHS 耗时 |
|---|---:|---:|---:|---:|
| 简化版 3 字 novv | 415 | **405** | 10 | 4.57s |
| 简化版 3 字 vv | 537 | **433** | 104 | 5.72s |
| 优化版 3 字 novv | 457 | **406** | 51 | 5.40s |
| 优化版 3 字 vv | 591 | **529** | 62 | 21.45s |
| 简化版 4 字 novv | 213 | **203** | 10 | 27.87s |

8 字长表示例（简化版 8 字 novv random）：普通算法 80 行，120 秒 HiGHS 得到 79 行可行解、严格下界 76 行，尚未证明最优；16 线程 240 秒仍未闭合差距。

## 批量生成与利用率

```powershell
python -X utf8 generate_suite.py --output-dir 录音表全集 --orders random vowel
```

默认批量生成会先检查两个内置 presamp，再生成简化版/优化版的 3～10 字、`vv`/`novv` 核心表，并写出 `录音表统计.md`、`录音表统计.json`。`--orders` 默认只生成 `random`；可加 `vowel` 或 `consonant`。

利用率为：

```text
每行理论容量 = 2L - 1（L 为每行槽位数，含 1 条 -CV、其余 CV/CV_R、L-1 条 VC/VV）
理论容量 = 行数 × (2L - 1)
实际计入 = oto 唯一别名总数 - 唯一 -C 条数 - 唯一 V R 条数
利用率 = 实际计入 ÷ 理论容量 × 100%
```

批量脚本参数：

```text
--output-dir PATH       产物根目录，默认项目内 录音表全集
--lengths N [...]       字数列表，默认 3 4 5 6 7 8 9 10
--modes MODE [...]      vv / novv，默认 vv novv
--orders MODE [...]     random / vowel / consonant，默认 random
--presets KEY [...]     simplified / optimized，默认两者
--restarts N            每个配置搜索次数，默认 24
--seed N                随机种子，默认 20261226
--quiet                 不打印逐项进度
```

## 输出文件

| 文件 | 内容 |
|---|---|
| `Reclist.txt` | 每行一个 WAV 名，下划线分隔音素 |
| `oto.ini` | 对应的唯一别名和占位参数；数值仍需用自动/手工标记工具调整 |
| `presamp_effective.ini` | 当前 VV 模式对应的有效 presamp：兜底模式插入 `VV=...=0`，逐对 VV 模式移除它 |
| `report.json` | 行数、覆盖、利用率、VV/顺序模式、数学参考下界、搜索信息；全局路径另含上下界与最优证明标记 |

## presamp 检查器

双击 `检查presamp.bat`，或运行：

```powershell
python -X utf8 check_presamp.py
```

输入 presamp 路径（可拖入文件）后，会检查 `[VOWEL]`、`[CONSONANT]` 是否能正确读取，列出仅单边出现的音素、两段中的重复音素及出现行号/位置。拼音清单用英文逗号紧接输出，不留空格。

不想使用 Python 时，可直接双击 Release 包中的 `检查presamp.exe`；功能相同，并支持把 ini 拖到 EXE 图标上。

## 构建 Windows EXE 与发布包

打包脚本面向 64 位 Windows 和 Python 3.13。先安装依赖与 PyInstaller：

```powershell
python -m pip install -r requirements-build.txt
python -X utf8 windows_packaging/build_windows.py
```

在干净、已提交的工作区中，脚本会用 PyInstaller 生成单文件、带控制台的
`按配置生成.exe` 和 `检查presamp.exe`，自动对编译后的 EXE 冒烟测试（检查器、普通生成、
内置 HiGHS 全局求解），并在 `release/v<VERSION>/` 输出：

- 中文名的两个 EXE，以及供 GitHub 附件使用的 ASCII 别名副本；
- `UTAU-Reclist-Generator-v<VERSION>-Windows-x64.zip`：EXE、默认配置、示例 presamp、使用说明、第三方许可证；
- `UTAU-Reclist-Generator-v<VERSION>-Source.zip`：由 `git archive HEAD` 生成的完整源码归档；
- `SHA256SUMS.txt`：以上文件（中文名、英文别名及两个 ZIP）的校验值。

`VERSION` 文件是版本号的唯一来源。若只是开发时验证构建，可加 `--skip-source`（或 `--skip-smoke`）；
正式发布应提交改动后不加跳过参数重新构建。临时 PyInstaller 目录默认自动清理，`--keep-build` 可保留排查。
打包后的 EXE 仅依赖其内部内容，不需要目标电脑安装 Python、Highs 或 NumPy。

## 测试

```powershell
python -B -m unittest discover -s tests -v
```

普通测试使用标准库；运行 `tests/test_global_opt.py` 前需安装 `requirements-optimal.txt`。
