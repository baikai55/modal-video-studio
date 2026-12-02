# H3 时长与参考首帧核对

2026-11-27。自填时长与非裁剪的图片参考方案均已实现、部署；10秒视频和单图参考样片已真实生成，用户确认参考样片开头没有原参考图、后续画面连贯。完整验证记录见STATE。

## 时长

原网站`backend/config.py`的三档预设和`gpu/workflow.py`的参数白名单均固定124帧、24fps，实际约5.167秒。工作流本身把任务帧数传入H3节点的`length`，MP4完成检查再核对实际帧数。现按用户要求允许5–15秒整数，前端、接口和GPU白名单均同步；默认5秒和历史任务保持124帧。

[MiniMax H3官方仓库](https://github.com/MiniMax-AI/MiniMax-H3)公开规格为4–15秒、24fps。[项目固定的ComfyUI节点](https://github.com/Comfy-Org/ComfyUI/blob/1332fabfcc507aa7c548cd5152071ed494c207e8/comfy_extras/nodes_minimax_h3.py)说明约124–362帧为训练范围，按17k+5向上对齐；节点允许输入更大的数字不代表长片已验证。

对应名义5/10/15秒，对齐后是124/243/362帧，即约5.17/10.13/15.08秒。前端输入、任务API、后端存储帧数、GPU白名单和文档已同步。已有数据库保存num_frames/fps，延长输出不要求新增表或服务，也不扩大参考视频上传上限。

当前L40S/INT8组合已验证768×512的243帧文生输出，实际10.125秒，端到端约237.893秒。362帧及高清长片未GPU实测，也没有测定长片逐秒显存峰值；不能按秒数线性承诺耗时或成本。

## 第一帧参考图

`gpu/workflow.py`将图生上传图连接到`MiniMaxH3ImageToVideo.first_frame`。固定官方节点把它编码为`resolved_frame_index=0`的`minimax_keyframes`；这是首帧条件，流程没有在保存MP4时另行拼接参考图。

实际核对任务`9b9317c111fc490eaed00be9b94e4174`，input_id=`b219857b30e949dc9ae66036a96decee`，seed=2006945330，1344×768/124帧/24fps。第0帧和第1帧（约0.042秒）仍有参考图，第6帧（0.25秒）已经进入新画面。只删第一帧不能保证去净这条片头；这里没有测定精确切换边界。

采用非裁剪的参考方式：`MiniMaxH3ReferenceToVideo`将图片写入`minimax_refs`，没有把参考图固定到第0帧。提示词可明确引用`<Picture 1>`的人物或服装，并描述新场景中的连续动作；提示词保持用户原文。

界面现将原“多图参考”标为“图片参考”，一张图即可使用；原图生标为“首帧图生”，明确保留从原构图开始的用途。首帧图生上传后可点“用这张图作参考 · 不固定首帧”，图片、描述、时长和种子保留。沿用既有Ref2VA工作流，不更换模型或服务，不增加裁剪字段、数据库迁移或输出转码。

真实单图参考任务reference20261127a5输出768×512、124帧、约5.167秒。用户查看本地样片后确认开头没有参考图、后续画面连贯；本次画面结论来自用户描述。该模式避免强制首帧，模型仍可能自行复用某些参考构图，单条成功不能保证所有输入的生成质量。

## 可借鉴的GitHub实现

- [MiniMax-AI/MiniMax-H3](https://github.com/MiniMax-AI/MiniMax-H3)：官方时长/模式规格、FL2VA和Ref2VA区别、参考提示词指南。网站现有模型即可覆盖这些方向。
- [Comfy-Org/ComfyUI](https://github.com/Comfy-Org/ComfyUI/blob/1332fabfcc507aa7c548cd5152071ed494c207e8/comfy_extras/nodes_minimax_h3.py)与[官方参考工作流](https://github.com/Comfy-Org/workflow_templates/blob/21d7cc4fb9afd983957f2d2d6b1d583860ccb40b/templates/video_minimax_h3_r2v.json)：当前项目直接使用的实现，最适合借鉴帧数对齐和参考输入接线。
- [Wan2.1 VACE](https://github.com/Wan-Video/Wan2.1/blob/main/wan/vace.py)：参考图编码到条件序列，解码时排除参考部分，不把参考图作为最终视频片头。
- [HunyuanCustom](https://github.com/Tencent-Hunyuan/HunyuanCustom/blob/main/hymm_sp/diffusion/pipelines/pipeline_hunyuan_video_custom.py)：将参考图片编码为ref_latents，与待生成潜变量一起参与模型计算，输出保留生成视频部分。共同做法是区分参考条件与最终视频帧，当前H3的Ref2VA已提供相应入口，无需引入第三方运行时。
- [Hugging Face Diffusers的H3集成文档](https://github.com/huggingface/diffusers/blob/f53d552036a0d1bd5570782a39cd40cfabf112bc/docs/source/en/api/pipelines/minimax_h3.md)：同样区分fl2va/ref2va，并说明17k+5帧数约束。所读版本注明尚未进入正式发布，仅作为交叉核对；改用它会扩大依赖、权重和运行时变更范围，没有必要为了上述需求迁移。

GitHub页面转换服务曾对github.com返回403，已改读取公开raw源码并交叉核对；没有把访问失败当作资料确认。未安装第三方项目或运行其代码。
