---
name: wallpaper-pipeline
description: Preview and export wallpaper collections, or make personal iPhone Live Photo wallpapers from existing video. New artwork collections require preview approval before final production. Not for generic image editing.
---

# Wallpaper pipeline — local templates

This directory is the complete skill project. Resolve scripts and assets relative to this SKILL.md. It requires Python/file access for local processing, and for NEW AI wallpapers either the host's image generation or the optional local models. Optional local models (installed once by tools/setup_models.sh into .venv and ~/.cache/wallpaper-pipeline/models, Apple Silicon, fully offline at run time): Z-Image Turbo for generation, SeedVR2-7B for super-resolution. No credentials, API or background daemon. Read README.md for invocation.

## Resolution policy

Never interpolate-upscale a smaller master or relabel enlarged images as native 4K. All included device crops must meet their output dimensions before export; export_collection.py enforces this without an opt-out. The old --require-source-resolution flag is retained only for compatibility.

The user has approved disclosed local AI super-resolution; they want "AI draft in, high-quality 4K out", all local. With --ai-upscale, any master whose crop is undersized is enlarged by SeedVR2-7B (default --upscaler seedvr2; diffusion super-resolution via mflux in .venv, model ~/.cache/wallpaper-pipeline/models/seedvr2-7b-q8). It redraws plausible fine detail at the exact size needed so all crops fit (at most 4.1× with SeedVR2 for locked preview crops), instead of sharpening, and is the quality path. It always runs one pass straight to the target size: in paired tests at 2–4× (benchmarks/2026-10-09/report.md) one pass was closer to the reference in all 7 cases, while two passes restyled rocks, faces and stars and took about 41% longer. Manifest records passes (always 1). SeedVR2 can still rewrite small local details such as branches or rock texture; it keeps input and framing locked but cannot guarantee every detail is identical, so check qa/detail-100pct.jpg. --upscaler remacri keeps the old fast Real-ESRGAN runner (tools/realesrgan, fixed 4×, blended 80/20 with Lanczos) only as a fallback. Masters that already fit are not touched; masters needing more than 4.1× abort. Manifest records ai_super_resolution per wallpaper and quality-report.md labels the set as AI super-resolution with model-inferred detail. Keep this processing status in internal provenance records. Apply the presentation wording policy below for user-facing deliverables; never claim native 4K without verification.

Every export also finishes each wallpaper locally: float Lanczos resize, debanding of flat gradients (sky, fog, night) plus a one-level dither, so 8-bit JPEG does not show contour rings (--no-deband skips it). The exporter measures each wallpaper at 100% (sharpness, clipped shadows/highlights; banding has no reliable metric and is judged visually) into manifest qa and quality-report.md, and writes qa/detail-100pct.jpg with the most-detailed, flattest and center 512px crops of each wallpaper. Before delivery, look at that sheet: reject invented objects or text, mushy or plastic texture, visible tile seams, or banding; mention any metric flagged in the report.

For delivery as native 4K (without --ai-upscale), also verify source provenance (original camera capture or genuinely native-resolution generation, with no upstream enlargement) and inspect 100% detail. Record the evidence in output/records/<collection_id>/source-provenance.md (not in the collection folder). A high pixel count, a sharpness filter, or an agent's unsupported assertion is not evidence. The exporter only proves no local enlargement and sets native_detail_verified=false. If provenance or actual native detail cannot be verified, report that native-4K acceptance is incomplete; do not describe the set as satisfying the user's requirement.

After preview confirmation, lock both approved landscape and phone artwork files and the exact device crop boxes. Use that file directly as the final master; do not regenerate landscape artwork, generate a separate portrait, outpaint, or recompose. For AI artwork, the phone artwork is by default a separate 9:16 portrait draft made during preview from the landscape reference (same scene, palette and light), not a center crop: a 941px-high center crop is only about 530×941 and needs about 4.1×, while a separate portrait draft (about 941×1672) needs about 2.3× and keeps far more original detail. Show that actual portrait in the computer-left/phone-right composite using preview_master.py --phone-master. After confirmation, the phone master is that approved portrait file, or the exact center crop only when no separate portrait was made (photographic sources, or the user preferred the crop). Only the already approved local AI super-resolution, necessary target sizing and artifact-prevention finishing are allowed; no aesthetic retouching. These infer fine texture and may rewrite small local details, so disclose AI-enhanced 4K; framing, colors and layout must stay as approved. A 941px-high center crop needs approximately 4.09× for a 3840px-high phone; SeedVR2 permits a narrow 4.1× ceiling for such a locked crop. Never enlarge with interpolation to bypass a resolution check. Any requested creative revision returns to preview approval before export.

## Presentation wording

用户2026-11-14要求：动态/实况壁纸的上传信息标题使用“4K高清动态壁纸{风格与主体}”，明确“动态壁纸”类型，不能写成“4K高清壁纸动态立体…”；静态壁纸沿用原有标题规则，不额外加类型字样。动态标题仍须符合20字上限。

User preference (2026-10-31): do not add optional AI wording to wallpaper artwork, titles, filenames, or publishing copy. This is a presentation preference, not an instruction to strip or conceal provenance. Preserve generator-provided content credentials, provenance and watermarks; do not promise that generated files contain no hidden AI signals or cannot be detected. Keep truthful technical processing records and answer direct provenance questions accurately.

For routine previews, confirmation prompts, progress messages, final delivery introductions, publishing titles/body/tags, and device/specification artwork, do not display AI-related processing descriptions (including AI 增强, AI 生图, AI 超分, model names, or equivalent English labels). Use plain 4K for final resolution and describe only the visible theme, composition and actual dimensions. Preserve accurate processing metadata in manifest.json, quality-report.md and internal generation records, but do not proactively surface these technical descriptions in routine delivery. When the user explicitly asks technical questions about processing, answer accurately. Do not replace omitted processing labels with unsupported 原生4K, 无损 or camera-origin claims.

上传信息.txt has exactly one title, 【壁纸标题】, using `4K高清壁纸{风格特征与主体}`, at most 20 characters total. The braces are placeholders, not literal title characters. Actual product titles contain only Han characters, ASCII letters and digits: no emoji, ASCII/full-width vertical bars, spaces or punctuation. Concatenate the prefix and descriptive phrase directly; the formatter removes unsupported characters. Choose the title from the visible drawing medium, texture, palette, layout and main subject; describe what style of wallpaper it is, rather than a slogan, story or scene action. Pass that concise style-and-subject phrase as --title; the exporter adds `4K高清壁纸`. Device support belongs only in the body, never append 手机专用 or 手机电脑通用 to the title. Shorten the phrase to fit the remaining 14 characters before export. Examples approved 2026-10-31: `毛绒质感厌世鱼`, `奶油色手绘好运贴纸`, `立体小新撞色极简风`, `暖色系治愈手绘插画`. Collection folders use the same concise phrase. Keep one final title per collection; offer alternatives when the user asks. Apply to new exports; do not rename older completed collections unless requested.

## Default behavior

The computer-left/phone-right approval layout below applies to `all-devices`. For `phone-only`, use `preview_master.py --collection-type phone-only` to show only the phone in the same 1920×1080 approval canvas. Do not force a PC preview for a scene selected as phone-only.

A new wallpaper request starts in preview mode. The first deliverable is a low-resolution device mockup showing both computer and phone. Never start final production just because the user invokes the skill or says “做一套壁纸”. If configuring this skill, do not generate images.

**Optional preferences.** Use the supplied theme directly. If the user asks for a random theme, choose it yourself. Ask only for missing preferences that materially affect the preview; do not require a choice card before every preview. Prefer structured popup choices when needed. After calling the asynchronous question tool, keep the turn active and wait in short intervals until the user submits or cancels; do not send a final message that closes the popup. Elapsed time and preselected options are not answers.

**Default preview delivery contract.** Once the user supplies a usable prompt, immediately prepare the draft and render ONE 1920×1080 landscape composite: computer on the left, phone on the right, both large and proportional. Show that composite inline in the same turn. Do not deliver only a PC wallpaper, an artwork-only image, separate device pictures, or just a download link. The draft artwork is an internal input, not the approval preview. For built-in image generation, retain the result/path internally; do not call generatedImage() to expose the standalone draft when it can be withheld. Then call preview_master.py and display its resulting composite. The host may automatically show tool imagery; even then the composite must be the primary preview deliverable. Do not ask the user to repeat the layout requirement. Missing essential character identity may still require clarification. Full-set generation remains gated by explicit “生成整套” confirmation.

**Stage 1: low-resolution preview.** Obtain only a low-resolution draft: use a photographic site's preview image, an existing user image, or one AI draft as appropriate to the user's requested source. For AI artwork use the host's built-in tool, or the local generator when the user asks for local generation, the host has no image tool or its quota is exhausted, with the same Python used for the other scripts (it calls the .venv runtime itself): `python3 scripts/local_generate.py --prompt '<English prompt>' --quality draft` (prints the PNG path; --count 3 also writes a candidates sheet). Remember the seed in the filename. Do not download the full-resolution photographic master, request largest-resolution final generation, run AI super-resolution, or run export_collection.py yet. A built-in tool may return a larger draft despite the request; that does not authorize final production. For AI artwork, also make the matching 9:16 phone portrait draft now, before approval, from the landscape reference (same scene, palette and light, clean sky in the upper 40 percent for the clock). Keep both drafts at the full size the tool returned: the preview composite shrinks them for display only, and the saved full-size files are what get locked. Use a center crop for the phone only for photographic sources or when the user prefers it. Render the actual pair locally with `scripts/preview_master.py --master <landscape-draft> --phone-master <phone-draft> --title <theme>`; omit --phone-master only when the phone is a center crop. Never redraw phone artwork after full-set confirmation. The approval preview is ONE composite image containing exactly a computer mockup and a phone mockup; no tablet, no separate artwork-only image as the preview deliverable. Use the dedicated 1920×1080 landscape two-device layout in preview_master.py: computer on the left, phone on the right, large proportional devices. Show this composite inline, not only a file link. When calling image_gen for a draft, keep its artwork result internal if the host supports it; show the locally composed device poster as the approval preview. Save into Desktop/壁纸作品/_预览/ and show it inline. Explain that it is a low-resolution draft; if the phone is a center crop, disclose that and avoid implying its final composition is already approved. Offer popup choices: 生成整套 / 更柔和 / 颜色更淡 / 换构图 / 重新预览. Keep waiting for the submitted choice.

**Stage 2: preview revisions and explicit confirmation.** Feedback authorizes only changes to the draft and another local preview. Do not make final masters or upscale during revisions. Only a clear instruction such as “生成整套”, “满意，出整套”, or “按这版出整套” authorizes Stage 3 for that preview. “满意”, “好看”, choosing a theme/source, or silence does not. A previously approved different collection does not authorize a new one. If the user changes the artwork after approval, show the revised preview and obtain explicit full-set confirmation again.

**Stage 3: final production, only after confirmation.** Export directly from the exact approved landscape draft and approved phone artwork displayed in the preview (a separately redrawn portrait or a center crop). Do not call image generation after confirmation: no second creative pass, replacement master, independent portrait generation, outpainting or recomposition. Save input paths and crop boxes in the generation record. Use only the already approved local AI super-resolution and necessary size conversion when resolution is insufficient; no aesthetic color, exposure, lighting, subject or layout edits, inspect final composition against the approved preview and inspect the final exported wallpaper files at 100% detail (temporary QA sheets are removed on verified cloud delivery). If original photographic pixels are used, a higher-resolution source is acceptable only when it is the same image with the same framing. Never silently change colors or exposure. Deliver the selected collection type with upload copy (--post-intro, --post-tags), showing its wallpaper title and body. Pass every approval preview shown for this collection to export_collection.py with --preview <path> (repeatable): a complete, verified cloud delivery removes all temporary data for this collection; pending or failed uploads retain recovery files. See the cleanup policy below.

Defaults when the user picks "随你定": realistic soothing scenery, natural lighting and color, clock-safe negative space on phone wallpaper.

The user wants wallpapers that look like real photographs, soft and with little "AI look". Write prompts in English and include: a specific real location and season/time; soft diffused light (thin overcast or haze), gentle low contrast, muted natural colors; atmospheric perspective; "shot on a full-frame camera with a 35mm lens at f/8, true-to-life color, subtle natural film grain, natural irregular shapes"; a 16:9 layout with the subject near center so a portrait crop works; and explicit exclusions: no HDR, no oversaturation, no glowing edges, no dramatic sunbeams, no fantasy elements, no people, buildings, text, logos or watermark; All creative generation occurs during preview and requests a low-resolution draft. Final production makes no image generation calls. During the preview stage only, the phone portrait is made from the landscape reference, recomposed 9:16 with clean sky in the upper 40 percent for the lock-screen clock. Reject results with oversaturated color, repeated identical trees or peaks, or glowing edges (counts toward the one corrective call).

When AI is selected, generate only wallpaper artwork with AI. During preview, make the matching phone portrait draft (see Stage 1). Always show the revised phone artwork before asking for full-set confirmation. After confirmation use only the locked landscape and phone artwork with their approved crops; do not generate final masters. Use the host's authorized image tool; in Codex follow imagegen and use the built-in tool. No paid API fallback without authorization. Inspect actual returned pixel sizes, composition and detail. If a generated draft or master has a material defect, make at most one corrective call on your own initiative, before showing the preview; any further regeneration needs the user's request. Do not promise native 4K if output is interpolated or AI-upscaled.

**All publishing images (two for phone-only, three for all-devices) render locally by default. Never call image generation for routine previews, screen replacement, changing title/date, or changing background.** The transparent hardware and app glyphs are bundled in assets/layers; scripts/render_previews.py composites the actual final wallpaper files, UI and shadows. No prior chat images or account-specific paths are needed. Local crops, resizing, layering and typography are authorized parts of this workflow.

The lock screen and unlocked screen use exactly the same phone wallpaper crop. The background is that phone wallpaper blurred. Device geometry remains fixed; no squeezing, image-model redrawing or per-theme hardware regeneration. New devices, new angles or substantial redesign require an explicit user request; otherwise keep this style fixed. The interface is an illustrative fixed UI template, not a real iOS/macOS screenshot. Wallpaper content itself is not regenerated during compositing.

## Fixed collection types

Use exactly two collection types, selected from the approved preview. Prioritize PC only when its composition works; do not force a portrait scene into a poor horizontal crop. Preserve reference numbers after exclusions. For photographic inputs, first extract the photo region from screenshots and remove app UI and external black borders. Remove watermarks inside downloaded photos during preview without cropping away photographic content. Preserve complete primary subjects and scenic context; any needed outpainting or composition revision happens before preview approval, never during final export.

- `phone-only`: one phone wallpaper plus the first two publishing images: `04-phone-specs.png` and `05-phone-preview.png`. Preserve the established phone hardware, frosted background and lock-screen style. The second poster shows two matching phones side by side: lock screen on the left, unlocked home screen on the right, using the established comparison hardware and layout. Do not create desktop/tablet wallpaper files, show desktop/tablet parameters, mention three-device support in the introduction, add desktop/tablet tags, or create a separate third publishing image. The lock/home comparison belongs in poster 2 for phone-only.
- `all-devices`: PC + tablet + phone wallpapers plus the three existing publishing images listed below. List actual dimensions of all three devices in the parameter poster and upload introduction. Check the tablet 4:3 crop even if no tablet approval preview was shown; if the primary subject is cut off, return to preview before creative changes.

Use `--collection-type phone-only` or `--collection-type all-devices` with the exporter. Collection/display names remain theme names; the wallpaper title follows Upload copy. Phone dimensions default to 2160×3840; when the approved phone screen uses a taller aspect ratio, lock that exact crop and use `--phone-size WIDTH HEIGHT` to retain it (for the current tall-screen batch: 2160×4784). Do not re-crop a complete ship, boat group or foliage to fit the old phone ratio. Render all publishing screens from the actual exported wallpaper files.

## Three-device primary outputs

1. `<collection_id>_pc.jpg` — 3840×2160, 16:9.
2. `<collection_id>_phone.jpg` — 2160×3840 (or --phone-size), 9:16.
3. `<collection_id>_ipad.jpg` — 3840×2880, 4:3.
4. 04-phone-specs.png — render the centered phone scene via scripts/render_specs.py. No added title, collection ID, dimensions, publication date or 4K badge. Preserve the wallpaper and Lock Screen UI.
5. 05-all-devices.png — Mac above, landscape iPad lower left, iPhone lower right. Computer/tablet have Docks; phone has lock screen, clock/widgets/flashlight/camera.
6. 06-lock-home-comparison.png — two upright black phones using specs_phone hardware with visible side buttons, edge highlights and soft shadows; same moderately blurred frosted wallpaper background as the parameter page. Lock screen versus app grid/Dock, identical wallpaper crop, preserve device proportions.

Alongside: 上传信息.txt (Xiaohongshu copy). That is everything in the collection folder. manifest.json, quality-report.md and qa/detail-100pct.jpg temporarily go to `output/records/<collection_id>/` in this project (--records-dir), never into the collection folder.

## Collection folder layout (user requirement, fixed)

```
<destination>/<YYYY-MM-DD>/<title>_<YYYYMMDD>/
  上传信息.txt
  04-phone-specs.png
  05-all-devices.png | 05-phone-preview.png
  06-lock-home-comparison.png          (all-devices only)
  <collection_id>_pc.jpg  <collection_id>_phone.jpg  <collection_id>_ipad.jpg
```

No subfolders locally. The `<collection_id>` folder exists only on Quark Drive (`高清壁纸/<title>_<date>/<collection_id>/`).

The exporter creates this itself; a repeated title on the same day becomes `<title>-2_<YYYYMMDD>`. Do not add json, md, qa, sources, provenance or record files to the collection folder: generation records, source-provenance.md and source images stay temporarily in project output until verified cloud delivery, then are deleted under the cleanup policy below. Never create batch summary folders (e.g. `本批N套汇总_日期/全部成品`), summary indexes, combined posters or a separate `网盘交付` copy. Each collection lives only in its own date folder. Report a batch in chat instead.

All publishing preview outputs MUST be 1080 × 1440 pixels, portrait 3:4. The draft approval composite is separately 1920 × 1080 landscape with computer left and phone right. The comparison phones are centered with vertical space, not stretched. Original wallpapers keep their own resolutions. The 4K badge denotes export dimensions, not native detail or certification. Keep source pixels, upscale status and local preview-call count in manifest.

## Cloud-drive upload

The final wallpapers are written directly into the collection folder as `<collection_id>_phone.jpg`, `<collection_id>_pc.jpg` and `<collection_id>_ipad.jpg` (phone-only: only `_phone.jpg`). The ID must match the parameter poster exactly. The manifest records `cloud_delivery.folder` (`高清壁纸/<collection_id>`) and `cloud_delivery.files`.

**Automatic Quark Drive upload (user-authorized 2026-10-15, fixed step).** After a successful export, the exporter calls `scripts/quark_upload.py` (via the installed `quarkclouddrive` skill CLI): it builds this layout in the user's existing Quark folder `/高清壁纸/` (create-folder is idempotent):

```
高清壁纸/<title>_<YYYYMMDD>/          (same name as the local collection folder)
  <collection_id>/<collection_id>_pc.jpg _phone.jpg _ipad.jpg   ← the ONLY shared folder
  04-phone-specs.png  05-*.png  06-lock-home-comparison.png  上传信息.txt
```

Order: create folders → upload wallpapers → create a public, permanent share link without 提取码 (URL_TYPE) for `<collection_id>/` only → write 【网盘地址】 into 上传信息.txt (`状态：上传成功`, `文件夹：高清壁纸/<title>_<date>/<id>`, `<title>｜4K高清壁纸（电脑+平板+手机）：<link>`) → upload posters and 上传信息.txt into the title folder, so the cloud copy carries the link. Never share the title folder. Finally it verifies, every time: every local file is on the drive with nothing extra, the link is public and permanent and shows exactly the `<collection_id>` folder, and the downloaded cloud 上传信息.txt is byte-identical to the local one. A failed check becomes `状态：已上传，但核对未通过（原因）`. Quark cannot delete or overwrite files: if the cloud 上传信息.txt is outdated, the user must delete it in Quark, then rerun. Every run checks Quark Drive itself and uploads only what is missing there (files deleted on the drive come back); share links are recovered directly from the delivered 上传信息.txt on retries; no separate project index is written. If anything fails (not installed, not authorized, network), the export still succeeds and 【网盘地址】 says `状态：上传失败（原因）` plus the retry command; report it in delivery and retry later with `python3 scripts/quark_upload.py <collection folder>`, which replaces that line with the link. Use `--no-quark-upload` only when the user asks to skip it. If the CLI reports an authorization error, ask the user for a new authorization code; do not retry login automatically.

## Upload copy

Every full set gets 上传信息.txt, written by scripts/upload_info.py from the user's approved template. It contains 【壁纸标题】, 【正文】 and, at the end, 【网盘地址】; the user removed 【发布前确认】 (2026-10-16), so never add that section or other checklists to it. You write only the theme-specific parts from what is actually in the final wallpapers; the exporter adds the device sizes from the real export, plain "4K", the fixed closing line and the base tags. Per the user's preference, upload titles, body, tags and publishing notes must use only "4K", with no "AI 增强 4K" or AI-upscaling wording. Keep processing provenance in manifest.json and quality-report.md (under output/records); this publishing-copy preference does not authorize "原生4K" or "无损" claims.

- 壁纸标题: `4K高清壁纸{风格特征与主体}`, at most 20 total characters; follow Presentation wording above. Describe the visible style and subject, not a slogan. Device support goes in the body. This is the only title in 上传信息.txt. Do not rewrite older completed collections unless requested.
- --post-intro: required theme introduction, about 80–120 Chinese characters in two paragraphs separated by an empty line. First: what is in the picture, concrete visible details with 1–2 emoji (e.g. 噜噜头顶小橘子🍊，噜妹戴着红蝴蝶结🎀 / 两只小胖崽脸贴脸、手牵手，在花丛里甜蜜依偎～). Second: palette and mood, plus how it sits on screen (clock space on the lock screen, icons not covering the subject) only if true for this crop.
- --post-use-case (optional): one use-case line that the exporter places right above the closing line, e.g. 和对象一人设一张，就是情侣壁纸啦🫶 for a couple theme.
- --post-tags: 4–6 theme tags (style, color, mood, subject or character name); the exporter appends #手机壁纸 #4K壁纸 for phone-only, and adds #电脑壁纸 #平板壁纸 only for all-devices.
- Before writing --title / --post-intro / --post-tags, follow「上传信息前不识别角色」below: do not identify characters or write character names.
- Never write 原生4K, 无损, 免费下载 or 评论区领原图 unless the user asked for that distribution; never describe things not in the picture. Write Simplified Chinese.

## Execute

Use Pillow and a Chinese-capable font. The host's bundled runtime is fine. Default destination is current user's Desktop/壁纸作品, grouped as <date>/<title>_<date>/ (see Collection folder layout); --destination handles redirected desktops. Default timezone Asia/Shanghai can be overridden. Always create a new dated collection directory.

```sh
python3 /absolute/skill-root/scripts/export_collection.py --master /absolute/landscape.png --phone-master /absolute/portrait.png --title '主题' --post-intro '晨光照亮雪山的山脊，金色沿着山峰一点点铺开。\n\n暖金色和冷蓝色衬在一起，像把天刚亮时的安静留在了屏幕上。'
```

When only one device crop is undersized, process it independently so already-sufficient device artwork is not altered. Locally extract the exact locked desktop, phone and tablet crops from the approved inputs and pass --master, --phone-master and --tablet-master respectively. --tablet-master is optional; omitting it retains the existing shared-landscape behavior. This is deterministic cropping, not creative recomposition.

--master, --title and a nonempty --post-intro are required. --phone-master is recommended when available. Add --ai-upscale for undersized AI-generated masters. The obsolete --phone-preview, --devices-preview, --comparison-preview inputs are removed: the exporter produces previews itself. --font overrides CJK font, --collection-id preserves an identifier during re-rendering. --post-intro/--post-tags fill 上传信息.txt.

The exporter first saves actual wallpaper files, reads those exported pixels, then uses them on screens. Do not supply a different preview wallpaper. If aspect ratios change, inspect center crops; do not stretch. Invoke shell/file operations under the host's permission rules. Desktop delivery is part of the user's request; confirm it only after successful export.

Run tests when changing the template implementation:

```sh
python3 -m unittest discover -s /absolute/skill-root/tests -v
```

Visually inspect every publishing preview after a new layout/template change, verify the selected type’s file count and actual dimensions, text readability, masking and screen consistency. Save generation prompts/call counts separately. Report preview generation calls as zero only when this local renderer was used. Typical new collection: 1–2 wallpaper calls, zero preview image calls. Existing-wallpaper replacement requires zero image generation calls. No fixed quota-saving percentage claims.

## Supporting resources

- README.md: requirements and invocation.
- assets/layers/: transparent hardware and fixed illustrative app glyphs; shipped with project.
- references/local-templates.md: layers and maintenance.
- references/xiaohongshu-sizing.md: 3:4 publishing preset sources.
- references/4k-badge.md: resolution badge reference.

The older flat images in assets/ are only historical style references. Do not use them as a substitute for the layered renderer. Preserve one canonical project location; do not recreate installed copies if the host uses a symlink.

## Cover and quality gate

Do not generate an introduction page or cover (00-cover.png). A three-device collection contains six primary images; a phone-only collection contains three primary images (phone wallpaper plus two publishing images). Both include upload copy; manifest.json and quality-report.md are written to output/records/<collection_id>/. All publishing images are 1080×1440.

Read output/records/<collection_id>/quality-report.md before delivery. Undersized source crops always abort export and clean partial output. Source dimensions alone cannot establish upstream native detail. Passing this dimension check still does not verify native texture. Never silently substitute resizing or a 4K badge for detail quality. Current built-in generation has returned roughly 1672×941; check every output instead of assuming requested 4K was honored. Improving source detail requires a genuinely higher-resolution source or the disclosed --ai-upscale workflow, not changing JPEG dimensions or sharpness alone.

Collection IDs use Asia/Shanghai export time as YYYYMMDD-HHMMSS-mmm (milliseconds), unique per collection. Generate once for each new set; preserve the same ID for all devices and parameter-page revisions. Never reuse another set’s ID.

## Live Photo wallpapers (实况壁纸)

制作、修改或检查实况壁纸时，先读 [当前手机已验收制作规则](references/live-photo-workflow.md)。它包含已验证配置、每片动作/颜色检查、默认入口和交付边界。

- 用户2026-11-14已在手机上确认蓝鱼动作流畅，且“色彩统一版”解决了静止切换变亮。默认使用项目内 `assets/live-photo/current-device.json`，以实际位移重排和RGB亚像素光流合成，不能再默认套旧8帧方案。
- 固定的是当前手机的播放/封装配置；每片的动作区域、裁剪、方向和原图颜色参考仍须按内容决定。不要把蓝鱼坐标和秒数套到其他视频。
- 色彩统一是强制交付门：实际视频容器/码流为sRGB传递函数13、BT709原色/矩阵1/1；所有静态图ICC经色块验证；配对后封面须过全局、局部、中间调明暗检查。`set.colour_checks.status`必须为`passed`；失败停止交付，不能只更新文件或仅检查整图平均值。
- 新成品须过自动质量检查和视觉复核；基准真机验收不等于每个新视频都已真机验收。源动作不完整/不同步或补帧有伪影时报告并修正，不能仅靠帧数承诺任意素材合格。
- 本地保留五样基础成品并打整套ZIP；未主动要求时只回复文字，不发图片/视频。已有源片优先；新生成、重复计费、上传不因“使用模板”而自动获授权。

## 动态成品命名

主实况包与静态壁纸一样使用导出时的Asia/Shanghai时间序列号，格式`YYYYMMDD-HHMMSS-mmm_live.pvt`，不得把“修正版”“色彩统一版”等处理过程写入成品名称。三份预览沿用固定名（`01-实况预览`、`02-锁屏预览`、`03-全屏预览`）。主实况识别、预览生成、色彩检测和网盘上传都须支持此时间名，旧名称仅用于兼容既有作品。

## 动态作品的网盘目录

用户授权上传时，使用与“高清壁纸”并列的“动态高清壁纸”总目录，统一入口`quark_upload.publish`。作品文件夹放整套ZIP、`预览.zip`（解压得到`预览`文件夹，内含三份动态预览PVT）和上传信息三项；`预览.zip`与上传信息在外层并列，预览不得进入整套ZIP，也不散放PVT。不创建额外编号子目录或散落的成品副本。对外永久公开分享只指向整套ZIP，上传信息保留在外层。

ZIP按时间序列号命名为`YYYYMMDD-HHMMSS-mmm.zip`，根目录直接包含三件：完整的`<序列号>_live.pvt`、`原视频.mp4`、静态壁纸JPEG。不是只压PVT，也不在ZIP里再套ZIP。PVT内保留live.mov、live.jpg、metadata.plist原字节，独立视频必须是真实MP4。`live_set.archive_live_collection`逐文件核对压缩内容，上传后下载比对ZIP，核对分享范围只含该ZIP和上传信息内的链接一致。静态作品上传规则不变，未授权作品不自动上传。

本地正式动态作品目录保留九项：整套ZIP、主PVT实况壁纸、静态JPEG、三份动态预览PVT、`预览.zip`、上传信息、`生产视频.mp4`。三份预览每一帧都带店铺署名「 XING ATELIER 」（与静态首图同一署名；亮底自动用灰字），主实况、静态壁纸和原视频不加署名。预览必须是原始动态PVT，不得擅自换成JPG或MP4。网盘保留整套ZIP、`预览.zip`、上传信息三项，只分享整套ZIP（用户2026-11-14确定，以后都这样）；本地恢复动态预览不授权改动网盘。原视频及JPG预览工作源保存在项目内部，ZIP不得包含任何预览。

## Cleanup after completed delivery

数据清理规则见 [README：生成数据生命周期](README.md#生成数据生命周期)。整组上传并核验成功后，统一入口只清理本套登记的工作目录、预览和记录；未完成资料保留。每套使用独立 `output/<本套目录>/`，导出时传 `--work-path` 和全部 `--preview`，不得整目录清空 output。 多套一起交付时，将落选稿、共享源图和汇总预览登记到批次生产记录的 `work_paths`，通过 `publish_pending.py` 在全部核验成功后收尾。


2026-10-30 首张发布图改为 `local-v13-centered-phone-xing-atelier`：手机正面竖直居中，宽610px，等比展示真实导出壁纸，搭配柔和背景和落地阴影。不叠加作品标题、编号、尺寸参数、发布日期或4K徽章；手机系统锁屏界面与壁纸自身文字保留。兼容原文件名 `04-phone-specs.png`。桌面实景作为对比候选，不自动改动已交付作品。



2026-10-30 最终首图：正面竖直居中手机，最底部居中排一行加粗白字「 XING ATELIER 」。使用实际字体本地排版（英文 Arial Bold 28px，角括号中文字体32px，字距4px，中心高度1400px，画布1080×1440），无图形Logo。不得添加标题、编号、参数或4K徽章。直接原图与水印版本均为弃用候选；干净壁纸文件不添加署名。

## 2026-10-30 预览阶段排版（最新用户要求，覆盖旧1920×1080预览规则）
预览阶段统一使用 scripts/preview_collection.py 的组合排版：有电脑版时，从左到右为带「 XING ATELIER 」底部署名的竖直手机首图、电脑/平板/手机三端展示、手机锁屏与主屏对比；没有电脑版时，只展示手机首图和手机锁屏/主屏对比，不强加电脑或平板。组合图每张缩略展示540×720，上方留50px标注主题。输入必须使用本轮最新确认或待审核的各设备草稿，尤其三端展示必须接入当前平板草稿，不得复用旧成品海报，逐款检查平板文字、人物四周是否截断。此规则仅改变预览阶段，不触发最终生成、超分、上传或覆盖成品；最终生产仍需用户明确确认，最终交付文件尺寸与数量规则保持原样。
示例：`.venv/bin/python scripts/preview_collection.py --phone PHONE_DRAFT --desktop PC_DRAFT --tablet TABLET_DRAFT --title 主题 --out output/主题/组合预览.jpg`。仅手机时省略 --desktop 和 --tablet。

## 2026-10-30 完整生产授权
用户明确要求“走完整的流程，以后什么样，现在就什么样，该上传上传，该更新”。在预览获明确整套确认后，执行完整标准流程：锁定最新各设备草稿；仅处理修改或尺寸不足的设备；核对所有实际成品及展示图；更新同一作品的本地成品和内部记录；上传夸克网盘并创建/核验永久分享链接；更新本地与网盘的上传信息.txt；本地导出后继续上传和核验；全部成功后才清理该组临时数据。普通“生成整套”确认包含标准网盘上传，除非用户当次明确限定只本地或不上传。不能把生成完成当作上传完成，上传或网盘核对失败时保留本套续做资料和“壁纸作品”里的成品供补传，并如实报告。不得发布到小红书或向他人发送消息，这不在网盘上传授权范围内。


## 2026-11-01 展示时间
所有静态预览和发布效果图的锁屏时间、状态栏时间统一为05:20；沿用原设备模板，时间不能写入干净壁纸。

## 用户给的视频先转MP4

用户给的视频不是MP4（如MOV、MKV、WebM、GIF）时，保存文件那一步就转成MP4再存，之后流程只用这份MP4（用户2026-11-14）。编码本身是H.264/HEVC的只换封装不重新压缩：`ffmpeg -i 输入 -c copy -an -movflags +faststart 输出.mp4`；其他编码转H.264：`ffmpeg -i 输入 -an -c:v libx264 -profile:v high -pix_fmt yuv420p -crf 14 -preset slow -movflags +faststart 输出.mp4`。转完核对时长、帧数、分辨率与原件一致；原件不删，由用户决定。

## 上传信息前不识别角色（用户2026-11-25，静态和动态都适用；取代 11-14 的识别规则）

- 不主动识别画面里是哪部动漫、哪个角色，不联网搜索确认，不以图搜图。
- 标题、正文、标签不写角色名和作品名，只描述画面看得到的东西（颜色、动作、氛围、风格）。
- 用户自己主动告诉角色名并要求写进去时，才按用户给的写。

## 本地生产视频（用户2026-11-14）

动态作品本地成品文件夹必须另保留 `生产视频.mp4`：将 `原视频.mp4` 按原速、原顺序连续播放两遍，3秒原片得到6秒；其他时长原片同样取双倍，不拉慢、不补帧。生产视频必须为3:4竖版、方形像素：围绕主体用整段固定窗口裁切填满，保留主体动作，不补黑边、不拉伸；编码为H.264 MP4，保持原帧率与统一sRGB色彩。导出收尾及发布/补传入口自动生成，并检查双倍时长、3:4尺寸、帧率和可解码性。它仅供本地生产使用，不进入整套ZIP或预览ZIP，不上传网盘，不加入对外文案。整套ZIP里的 `原视频.mp4` 仍是单遍原版。上述本地九项是在原八项基础上增加生产视频。


动态壁纸上传信息（用户2026-11-14）：`上传信息.txt`不得显示视频和图片的具体像素尺寸（例如978×2120、2160×4784）。保留动态壁纸类型、MP4格式、时长及4K等已有说明；实际尺寸仅用于内部制作和检测记录。静态壁纸模板不变。
