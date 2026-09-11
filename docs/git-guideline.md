# geoAgent Git 规范（v1 · 2026-09-11）

> 全队照这份来，分支别再各起各的名字。三句话记牢：
> **main 只管部署 / dev 是集结点 / 你的活永远在一条独立分支上做，成型后 PR 到 dev。**

---

## 1. 分支长什么样

```
main                 ← 只有可部署的稳定版本（本周打平：日常不推，或只在演示前合一次）
  └─ dev             ← 所有开发功能汇合的地方（默认开发基座）
       ├─ m2-pipeline     ← 文档管线（M2）—— 从 dev 拉出
       ├─ m3-engine        ← 检索引擎（M3）
       ├─ m4-management    ← 管理线（M4）
       ├─ m5-chat          ← 问答线（M5）
       └─ m6-qa            ← 测试（M6）
```

- **每块地盘一条专属分支**，命名 `m{n}-{帮手词}`：
  `m2-pipeline` / `m3-engine` / `m4-management` / `m5-chat` / `m6-qa`
- **修 bug 分支**：`fix/{地盘}-{简短描述}`，如 `fix/m4-login-403`
- 你只在自己那两条分支（地盘分支 + 该地盘的 fix 分支）上动手，**绝不直接改 dev / main**。

---

## 2. 日常怎么走（一天一次的操作）

```bash
# ① 从 dev 切出自己的地盘分支（只在认领当天做一次）
git checkout dev
git pull origin dev                # 拿队友最新
git checkout -b m4-management      # 以你的地盘命名

# ② 在自己的分支上写代码，提交
git add app/api/auth.py
git commit -m "m4: 登录接口通过 JWT 签发验证"

# ③ 傍晚合并一次：把 dev 的最新拉进来自检，避免冲突积压
git fetch origin
git merge origin/dev               # 有冲突就在本地解决
git push origin m4-management      # 推到远程，去 GitHub 建 PR → dev
```

### commit 消息格式
```
{m地盘标签}: {一句人话干了啥}
```
- 地盘标签：`m1` `m2` `m3` `m4` `m5` `m6`；修 bug 用 `fix`
- 好处：日志一眼能看出哪条线动了哪块，`git log --oneline` 直接当周报。
- 残缺不要提交半成品到分支主干——`git add` 之前先看 `git status`。

---

## 3. PR（合并请求）规则：永远 PR 到 dev

- **每次想要的合并都走 dev**：把自己的地盘分支 `→ PR → dev`。
- 为什么不是直接推到 dev：PR 会触发一次 review，队友能看见你改了哪些文件（尤其核心的 core/）。一周冲刺不搞太重的 code review，**至少看一眼「别踩两条铁律」**：core 里有没有领域词、有没有 fastapi。
- 冲突：谁先合，谁负责在本地把 dev merge 进来消冲突再推。别在 GitHub 网页上直接点 Resolve（容易坏）。
- 合并后，分支可以删也可以留（本周建议留到最后一起清）。

---

## 4. main 只在部署时碰

- **日常永远不把功能直接推到 main**。
- 你说"部署时 main = 把 dev 推到 main"，对——但 v1 本周**很可能不需要真上线**，所以 main 可以一直不动。
- 真要到那一步（演示需稳定版）：
  ```bash
  git checkout main
  git merge dev            # 或 gh pr create dev→main
  git tag v1.0.0
  git push origin main --tags
  ```

---

## 5. 红线（踩了会被队友拉黑）

1. 不把 `.env`、任何 API key 提交上去——`.gitignore` 已挡，push 前 `git status` 自查。
2. 不在 main / dev 上直接 commit 功能。
3. 两条业务线「一人一文件」，别把队友地盘的文件卷进自己的 commit——`git add` 用具体文件名，别 `git add .`。
4. 冲突不要慌：`git merge` 后看冲突文件，两边对着 CONTRACT.md 的归属决定留谁。拿不准群里问主人。

---

## 6. 第一次 clone / 关联远程

```bash
git clone https://github.com/Czj001001/geoAgent.git
cd geoAgent
git branch        # 应看到 main、dev
git checkout dev  # 开发从这里开始
```