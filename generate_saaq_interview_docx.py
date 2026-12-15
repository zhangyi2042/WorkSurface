#!/usr/bin/env python3
"""生成 SaaS 全栈开发工程师面试题 Word 文档"""

from docx import Document
from docx.shared import Pt, Cm, RGBColor, Inches
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.oxml.ns import qn
from docx.oxml import OxmlElement

doc = Document()

# ===== 页面设置 =====
for section in doc.sections:
    section.top_margin = Cm(2.54)
    section.bottom_margin = Cm(2.54)
    section.left_margin = Cm(3.18)
    section.right_margin = Cm(3.18)

# ===== 样式设置 =====
style = doc.styles['Normal']
style.font.name = '宋体'
style.font.size = Pt(12)
style.paragraph_format.line_spacing = 1.6
style.paragraph_format.first_line_indent = Cm(0.74)  # 2字符缩进

# 清除英文字体名
element = style.element
element.cnfChars = None

def add_cover():
    """添加封面"""
    for _ in range(6):
        doc.add_paragraph()
    
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run('SaaS 全栈开发工程师')
    run.font.size = Pt(28)
    run.font.bold = True
    run.font.name = '黑体'
    run.font.color.rgb = RGBColor(0, 51, 102)
    p.paragraph_format.first_line_indent = None
    p.paragraph_format.space_after = Pt(12)
    
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run('面试题与参考答案')
    run.font.size = Pt(20)
    run.font.name = '黑体'
    run.font.color.rgb = RGBColor(0, 51, 102)
    p.paragraph_format.first_line_indent = None
    p.paragraph_format.space_after = Pt(36)
    
    for info in ['覆盖：多租户架构 · 后端开发 · 前端开发 · 数据库 · DevOps · 系统设计',
                 '共 31 道核心题目 · 附参考答案与评分要点',
                 '',
                 '2026 年 7 月']:
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run = p.add_run(info)
        run.font.size = Pt(11)
        run.font.name = '宋体'
        run.font.color.rgb = RGBColor(102, 102, 102)
        p.paragraph_format.first_line_indent = None
        p.paragraph_format.space_after = Pt(6)
    
    doc.add_page_break()

def add_toc():
    """添加目录"""
    p = doc.add_paragraph()
    run = p.add_run('目 录')
    run.font.size = Pt(20)
    run.font.bold = True
    run.font.name = '黑体'
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.first_line_indent = None
    p.paragraph_format.space_after = Pt(24)
    
    toc_items = [
        '一、SaaS 架构与多租户（5 题）',
        '二、后端开发（8 题）',
        '三、前端开发（5 题）',
        '四、数据库（3 题）',
        '五、DevOps 与云原生（3 题）',
        '六、系统设计题（2 题）',
        '七、算法与编码（2 题）',
        '八、软技能与场景题（2 题）',
        '附录：备考 Checklist'
    ]
    
    for item in toc_items:
        p = doc.add_paragraph(item)
        p.paragraph_format.space_after = Pt(8)
        p.paragraph_format.first_line_indent = None
    
    doc.add_page_break()

def add_heading(text, level=1):
    """添加标题"""
    p = doc.add_paragraph()
    run = p.add_run(text)
    if level == 1:
        run.font.size = Pt(16)
        p.paragraph_format.space_before = Pt(18)
        p.paragraph_format.space_after = Pt(12)
        # 添加下边框
        pPr = p._p.get_or_add_pPr()
        pBdr = OxmlElement('w:pBdr')
        bottom = OxmlElement('w:bottom')
        bottom.set(qn('w:val'), 'single')
        bottom.set(qn('w:sz'), '6')
        bottom.set(qn('w:space'), '1')
        bottom.set(qn('w:color'), 'CCCCCC')
        pBdr.append(bottom)
        pPr.append(pBdr)
    else:
        run.font.size = Pt(13)
        p.paragraph_format.space_before = Pt(14)
        p.paragraph_format.space_after = Pt(6)
        run.font.color.rgb = RGBColor(0, 51, 102)
    run.font.bold = True
    run.font.name = '黑体'
    p.paragraph_format.first_line_indent = None
    return p

def add_question(title, tag='核心'):
    """添加题目"""
    p = doc.add_paragraph()
    run = p.add_run(title)
    run.font.size = Pt(12)
    run.font.bold = True
    run.font.name = '黑体'
    run.font.color.rgb = RGBColor(0, 51, 102)
    p.paragraph_format.first_line_indent = None
    p.paragraph_format.space_before = Pt(10)
    p.paragraph_format.space_after = Pt(4)
    
    # 添加标签
    colors = {'核心': RGBColor(0, 51, 102), '重要': RGBColor(133, 100, 4), '高阶': RGBColor(114, 28, 36)}
    p_tag = doc.add_paragraph()
    p_tag.paragraph_format.first_line_indent = None
    p_tag.paragraph_format.space_after = Pt(6)
    run_tag = p_tag.add_run(f'【{tag}】')
    run_tag.font.size = Pt(9)
    run_tag.font.name = '宋体'
    run_tag.font.color.rgb = colors.get(tag, RGBColor(0, 51, 102))
    # 添加背景色
    rPr = run_tag._r.get_or_add_rPr()
    shd = OxmlElement('w:shd')
    shd.set(qn('w:fill'), {'核心': 'DBE5F1', '重要': 'FEF3CD', '高阶': 'F8D7DA'}.get(tag, 'DBE5F1'))
    shd.set(qn('w:val'), 'clear')
    rPr.append(shd)

def add_answer(text, indent=True):
    """添加答案文本"""
    p = doc.add_paragraph()
    run = p.add_run(text)
    run.font.size = Pt(11)
    run.font.name = '宋体'
    p.paragraph_format.space_after = Pt(4)
    if not indent:
        p.paragraph_format.first_line_indent = None
    return p

def add_bold_answer(text, indent=True):
    """添加加粗答案"""
    p = doc.add_paragraph()
    run = p.add_run(text)
    run.font.size = Pt(11)
    run.font.name = '宋体'
    run.font.bold = True
    p.paragraph_format.space_after = Pt(4)
    if not indent:
        p.paragraph_format.first_line_indent = None
    return p

def add_flow(text):
    """添加流程图"""
    p = doc.add_paragraph()
    run = p.add_run(text)
    run.font.size = Pt(10)
    run.font.name = 'Courier New'
    run.font.color.rgb = RGBColor(0, 51, 102)
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.first_line_indent = None
    p.paragraph_format.space_before = Pt(6)
    p.paragraph_format.space_after = Pt(6)
    # 添加虚线边框
    pPr = p._p.get_or_add_pPr()
    pBdr = OxmlElement('w:pBdr')
    for side in ['top', 'left', 'bottom', 'right']:
        border = OxmlElement(f'w:{side}')
        border.set(qn('w:val'), 'dashed')
        border.set(qn('w:sz'), '4')
        border.set(qn('w:space'), '4')
        border.set(qn('w:color'), '999999')
        pBdr.append(border)
    pPr.append(pBdr)

def add_code(code_text):
    """添加代码块"""
    p = doc.add_paragraph()
    run = p.add_run(code_text)
    run.font.size = Pt(9)
    run.font.name = 'Courier New'
    p.paragraph_format.first_line_indent = None
    p.paragraph_format.space_before = Pt(4)
    p.paragraph_format.space_after = Pt(4)
    # 设置背景
    pPr = p._p.get_or_add_pPr()
    shd = OxmlElement('w:shd')
    shd.set(qn('w:fill'), 'F5F5F5')
    shd.set(qn('w:val'), 'clear')
    pPr.append(shd)

def add_note(text):
    """添加加分点提示"""
    p = doc.add_paragraph()
    run = p.add_run(f'💡 加分点：{text}')
    run.font.size = Pt(10)
    run.font.name = '宋体'
    p.paragraph_format.first_line_indent = None
    p.paragraph_format.space_before = Pt(6)
    p.paragraph_format.space_after = Pt(6)
    # 黄色背景
    pPr = p._p.get_or_add_pPr()
    shd = OxmlElement('w:shd')
    shd.set(qn('w:fill'), 'FFF8E1')
    shd.set(qn('w:val'), 'clear')
    pPr.append(shd)

def add_table(headers, rows):
    """添加表格"""
    table = doc.add_table(rows=1 + len(rows), cols=len(headers))
    table.style = 'Table Grid'
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    
    # 表头
    for i, header in enumerate(headers):
        cell = table.rows[0].cells[i]
        cell.text = ''
        p = cell.paragraphs[0]
        run = p.add_run(header)
        run.font.size = Pt(10)
        run.font.bold = True
        run.font.name = '宋体'
        p.alignment = WD_ALIGN_PARAGRAPH.LEFT
        # 背景色
        shading = OxmlElement('w:shd')
        shading.set(qn('w:fill'), 'E8EDF3')
        shading.set(qn('w:val'), 'clear')
        cell._tc.get_or_add_tcPr().append(shading)
    
    # 数据行
    for row_idx, row_data in enumerate(rows):
        for col_idx, data in enumerate(row_data):
            cell = table.rows[row_idx + 1].cells[col_idx]
            cell.text = ''
            p = cell.paragraphs[0]
            run = p.add_run(data)
            run.font.size = Pt(10)
            run.font.name = '宋体'
    
    doc.add_paragraph()

def add_checklist(items):
    """添加清单"""
    for item in items:
        p = doc.add_paragraph()
        run = p.add_run(f'☐  {item}')
        run.font.size = Pt(11)
        run.font.name = '宋体'
        p.paragraph_format.first_line_indent = None
        p.paragraph_format.space_after = Pt(4)

# ===== 生成文档 =====

# 封面
add_cover()

# 目录
add_toc()

# ===== 第一章 =====
add_heading('一、SaaS 架构与多租户')

add_question('Q1 多租户架构有哪几种模式？各自的优缺点是什么？', '核心')
add_answer('考察点：数据库隔离策略的权衡、成本与扩展性的平衡、合规要求')
add_table(
    ['模式', '说明', '优点', '缺点'],
    [
        ['独立数据库', '每个租户一个独立的 Database', '数据完全隔离、备份恢复简单、安全等级高', '成本高、运维复杂、扩容困难'],
        ['独立 Schema', '共享数据库实例，每个租户一个 Schema', '隔离度较高、跨租户迁移较灵活', '仍有 Schema 数量上限'],
        ['共享 DB + 共享 Schema', '所有租户共享同一张表，通过 tenant_id 区分', '成本最低、资源利用率最高', '需严格保证数据不串、查询性能受租户规模影响'],
    ]
)
add_note('提及混合模式（大租户独立 DB，小租户共享 Schema），以及选择时需考虑合规要求（GDPR、等保三级等）')

add_question('Q2 如何在共享数据库模式下保证租户数据不串？', '核心')
add_answer('参考答案（四层防护）：', indent=False)
add_answer('1. 应用层强制注入 tenant_id：所有查询/写入自动带上 WHERE tenant_id = ?，通过中间件或 ORM 拦截器实现')
add_answer('2. 数据库层 Row-Level Security（RLS）：PostgreSQL 的 RLS 策略，在 SQL 引擎层面过滤')
add_answer('3. 数据访问层封装：DAO / Repository 层强制校验租户上下文，禁止裸 SQL')
add_answer('4. 审计日志：记录所有数据操作的租户上下文，异常行为告警')
add_answer('5. 单元测试覆盖：多租户隔离测试，确保没有 SQL 注入或遗漏 tenant_id 的 bug')
add_note('提及 CQRS 或事件溯源架构天然支持租户隔离')

add_question('Q3 SaaS 产品的白标（White Label）定制如何实现？', '重要')
add_flow('核心思路：配置驱动 + 动态渲染')
add_answer('1. 品牌配置表：存储租户的 Logo、配色方案、字体、域名绑定')
add_answer('2. 主题系统：CSS Variables / Tailwind Theme，运行时注入')
add_answer('3. 功能开关（Feature Flags）：租户级开关控制功能可见性')
add_answer('4. 动态路由：基于子域名或域名前缀路由到对应租户配置')
add_answer('5. 自定义页面：允许租户通过低代码 / JSON 配置自定义 Dashboard')
add_answer('6. 缓存租户配置：Redis 缓存租户白标配置，降低数据库压力')

add_question('Q4 多租户环境下如何做缓存？', '核心')
add_flow('核心原则：缓存 Key 必须包含租户标识')
add_answer('1. Key 前缀命名：tenant:{tenantId}:user:{userId}')
add_answer('2. 缓存淘汰策略：租户级 TTL + LRU，避免大租户占满缓存')
add_answer('3. 缓存穿透防护：布隆过滤器 + 空值缓存')
add_answer('4. 缓存更新：写入时失效（Cache-Aside）或延迟双删')
add_answer('5. Redis Cluster 分区：按租户 ID 哈希分片，避免热点')

add_question('Q5 租户数据备份与恢复方案？', '重要')
add_answer('1. 定时快照：每日全量 + 增量备份，保留 N 天')
add_answer('2. 按租户粒度导出：支持租户导出数据为 JSON / CSV')
add_answer('3. 跨可用区复制：主备数据库异步复制')
add_answer('4. 恢复演练：定期灾备演练，验证恢复时间目标（RTO）和恢复点目标（RPO）')
add_answer('5. 合规要求：GDPR 等要求支持"被遗忘权"，需实现租户级数据硬删除')

# ===== 第二章 =====
add_heading('二、后端开发')
add_heading('2.1 核心基础', 2)

add_question('Q6 RESTful API 与 GraphQL 如何选择？', '核心')
add_table(
    ['维度', 'RESTful', 'GraphQL'],
    [
        ['数据获取', '固定资源端点，可能过取或少取', '客户端按需请求，精准获取'],
        ['缓存', 'HTTP 缓存成熟（ETag / Cache-Control）', '需客户端缓存层（Apollo 等）'],
        ['版本管理', 'URL 版本号（/v1/ /v2/）', 'Schema 扩展 + 废弃字段'],
        ['复杂度控制', '路由级限流', '需 Query Depth / Cost 限制'],
        ['适用场景', 'CRUD 为主、缓存重要、移动端', '复杂嵌套数据、多数据源聚合'],
    ]
)
add_note('SaaS 建议：核心 API 用 RESTful（简单、生态成熟），Dashboard / 复杂查询用 GraphQL')

add_question('Q7 设计一个 SaaS 的权限系统（RBAC / ABAC）', '核心')
add_flow('推荐方案：RBAC + 数据权限 组合')
add_answer('RBAC 模型：', indent=False)
add_flow('用户 → 角色 → 权限 → 资源')
add_answer('核心表设计：', indent=False)
add_code('''-- 用户表
users (id, tenant_id, username, email)

-- 角色表
roles (id, tenant_id, name)          -- 管理员 / 编辑 / 查看

-- 权限表
permissions (id, resource, action)   -- users:read, users:write

-- 角色-权限关联
role_permissions (role_id, permission_id)

-- 用户-角色关联
user_roles (user_id, role_id)''')
add_answer('数据权限（行级）：', indent=False)
add_answer('· 管理员：可访问租户下所有数据')
add_answer('· 编辑：可访问自己创建的数据 + 分配的数据')
add_answer('· 查看：只读，仅自己相关数据')
add_answer('实现方式：', indent=False)
add_answer('· API 网关层校验：JWT Claims 包含角色信息')
add_answer('· 业务层校验：中间件验证 tenant_id + 角色权限')
add_answer('· 数据库层：RLS 策略或查询自动注入 tenant_id + 数据范围')
add_note('提及 ABAC（基于属性的访问控制），适合复杂场景如"仅在工作时间内访问敏感数据"')

add_question('Q8 JWT 的实现与刷新策略？', '核心')
add_flow('核心：Access Token + Refresh Token 双 Token 机制')
add_answer('流程：', indent=False)
add_answer('① 登录 → 签发 Access Token（短效，15min）+ Refresh Token（长效，7天）')
add_answer('② 请求 → 携带 Access Token → 鉴权通过')
add_answer('③ Access Token 过期 → 携带 Refresh Token 换新 Token')
add_answer('④ Refresh Token 也过期 → 重新登录')
add_answer('安全要点：', indent=False)
add_answer('· Refresh Token 存储：HttpOnly Cookie（防 XSS）或安全存储')
add_answer('· 吊销机制：Redis 存储黑名单，用户登出时加入')
add_answer('· 签名算法：RS256（非对称），私钥在服务端，公钥在前端验证')
add_answer('· Token Claims：包含 tenant_id、userId、roles、exp、jti')
add_answer('旋转策略（Refresh Token Rotation）：每次刷新时签发新的 Refresh Token，旧的加入黑名单，防止 Token 被盗后持续使用。')

add_question('Q9 如何处理大文件上传？', '重要')
add_flow('核心：分片上传 + 服务端合并 / 预签名 URL + OSS 直传')
add_answer('方案 A：服务端直传（适合中小文件，< 100MB）', indent=False)
add_answer('① 客户端分片：将文件切成 5MB 片段')
add_answer('② 上传分片：并发上传各分片（可断点续传）')
add_answer('③ 服务端接收：存储到临时目录')
add_answer('④ 合并分片：所有分片上传完成后调用合并接口')
add_answer('⑤ 验证完整性：MD5 / SHA256 校验')
add_answer('方案 B：预签名 URL + OSS 直传（适合大文件，推荐）', indent=False)
add_answer('① 客户端请求预签名 URL（带文件名、大小、MIME）')
add_answer('② 服务端生成 OSS 预签名 URL（有效期 5min）')
add_answer('③ 客户端直传 OSS')
add_answer('④ OSS 回调通知服务端（处理业务逻辑）')
add_answer('优化点：', indent=False)
add_answer('· 断点续传：记录已上传分片，失败时只传未完成部分')
add_answer('· 并发控制：限制同时上传分片数（3-5 个）')
add_answer('· 进度反馈：WebSocket / SSE 推送上传进度')

add_question('Q10 实现一个限流中间件？', '核心')
add_answer('算法选择：', indent=False)
add_answer('· Token Bucket：平滑限流，允许短时突发（推荐）')
add_answer('· 滑动窗口计数器：精确控制每秒 / 每分钟请求数')
add_answer('· 漏桶算法：匀速处理，适合固定速率场景')
add_answer('基于 Redis 的实现（滑动窗口）：', indent=False)
add_code('''const rateLimit = async (req, res, next) => {
  const key = `rate:limit:${req.tenantId}:${req.ip}`;
  const now = Date.now();
  const windowSize = 60000;  // 1分钟
  const maxRequests = 100;   // 每分钟100次
  
  const result = await redis.eval(`
    local key = KEYS[1]
    local window = ARGV[1]
    local max = ARGV[2]
    local now = ARGV[3]
    
    redis.call('ZREMRANGEBYSCORE', key, 0, now - window)
    local count = redis.call('ZCARD', key)
    
    if count >= max then return 0 end
    
    redis.call('ZADD', key, now, now)
    redis.call('EXPIRE', key, window / 1000 + 1)
    return 1
  `, 0, key, windowSize, maxRequests, now);
  
  if (result === 0) {
    res.status(429).json({ error: 'Rate limit exceeded' });
    return;
  }
  next();
};''')

add_heading('2.2 异步与消息队列', 2)

add_question('Q11 SaaS 中消息队列有哪些典型场景？', '核心')
add_answer('典型场景：', indent=False)
add_answer('① 异步通知：邮件 / SMS / Push 通知')
add_answer('② 报表生成：定时生成月度 / 季度报表')
add_answer('③ 数据同步：与第三方系统（ERP / CRM）数据同步')
add_answer('④ 事件驱动：用户注册、订单创建、套餐变更等事件')
add_answer('⑤ 日志聚合：应用日志写入消息队列，由日志服务消费')
add_answer('⑥ 批量任务：数据迁移、批量导入 / 导出')
add_answer('技术选型：', indent=False)
add_answer('· 低延迟 + 高可靠 → RabbitMQ')
add_answer('· 高吞吐 + 日志 → Kafka')
add_answer('· 轻量级 → Redis Streams / AWS SQS')

add_question('Q12 消息丢失 / 重复消费怎么处理？', '核心')
add_answer('防丢失：', indent=False)
add_answer('· 生产者确认：开启 Confirm 模式，Broker 返回 ACK')
add_answer('· 消费者确认：手动 ACK，处理成功后才确认')
add_answer('· 持久化：消息持久化到磁盘')
add_answer('· 死信队列：处理失败的消息进入 DLQ，人工介入')
add_flow('核心：消费端保证幂等性')
add_answer('防重复（幂等设计）：', indent=False)
add_answer('① 唯一消息 ID：每条消息带唯一 ID，消费前检查是否已处理')
add_answer('② 数据库唯一约束：业务主键唯一，重复插入自动失败')
add_answer('③ Redis 原子操作：SETNX 实现一次性处理')
add_answer('④ 状态机设计：订单状态只能单向流转，重复消息不影响最终状态')

add_heading('2.3 支付与订阅', 2)

add_question('Q13 设计 SaaS 订阅计费系统', '核心')
add_flow('租户 → 套餐 → 订阅 → 账单 → 支付记录')
add_answer('关键功能：', indent=False)
add_answer('① 套餐管理：免费版 / 基础版 / 专业版 / 企业版')
add_answer('② 试用机制：14天免费试用，到期前提醒')
add_answer('③ 升降级策略：升级立即生效（按天折算差价）；降级下个计费周期生效（防止数据丢失）')
add_answer('④ 使用量计量：API 调用次数、存储空间、用户数等')
add_answer('⑤ 发票管理：自动生成发票，支持导出')
add_answer('⑥ Webhook 对账：接收 Stripe / 支付宝回调，更新订阅状态')
add_answer('核心表设计：', indent=False)
add_code('''subscriptions (
  id, tenant_id, plan_id,
  status,                      -- trial / active / past_due / canceled
  current_period_start,
  current_period_end,
  cancel_at_period_end,
  canceled_at
)

billing_events (
  id, tenant_id,
  type,                        -- invoice.created, payment.succeeded
  amount, currency,
  occurred_at
)''')

add_question('Q14 支付回调如何保证安全？', '重要')
add_answer('1. 签名校验：验证回调请求的签名，确认来源合法性')
add_answer('2. 幂等处理：同一笔支付可能收到多次回调，需幂等处理')
add_answer('3. 重试策略：处理失败时延迟重试，避免数据不一致')
add_answer('4. 防重放攻击：回调携带时间戳，拒绝过期请求')
add_answer('5. 数据校验：校验金额、订单号等关键字段的一致性')

# ===== 第三章 =====
add_heading('三、前端开发')

add_question('Q15 React 中如何管理全局状态？', '核心')
add_table(
    ['方案', '适用场景', '优点', '缺点'],
    [
        ['Context', '低频更新的全局配置', '内置、简单', '更新触发全子树重渲染'],
        ['Zustand', '中等复杂度应用', '轻量、无 Provider、选择订阅', '生态不如 Redux 成熟'],
        ['Redux Toolkit', '大型应用', 'DevTools、中间件、时间旅行', '样板代码多'],
        ['Jotai / Recoil', '原子级状态', '细粒度更新', '学习曲线'],
    ]
)
add_answer('SaaS 推荐方案：Zustand', indent=False)
add_code('''import { create } from 'zustand';

interface AppState {
  user: User | null;
  tenant: Tenant | null;
  theme: 'light' | 'dark';
  setUser: (user: User) => void;
  setTenant: (tenant: Tenant) => void;
  toggleTheme: () => void;
}

export const useAppStore = create<AppState>((set) => ({
  user: null,
  tenant: null,
  theme: 'light',
  setUser: (user) => set({ user }),
  setTenant: (tenant) => set({ tenant }),
  toggleTheme: () => set((state) => ({
    theme: state.theme === 'light' ? 'dark' : 'light'
  })),
}));''')
add_answer('关键原则：', indent=False)
add_answer('· 尽量使用本地状态（useState），只在必要时提升到全局')
add_answer('· 敏感数据不存 localStorage（Token 存 HttpOnly Cookie）')
add_answer('· 配合 React Query / SWR 做服务端状态管理')

add_question('Q16 如何实现前端国际化（i18n）？', '核心')
add_answer('技术方案：i18next + react-i18next（React）/ vue-i18n（Vue）', indent=False)
add_answer('实现步骤：', indent=False)
add_answer('1. 消息文件组织：', indent=False)
add_code('''locales/
├── en/
│   ├── common.json
│   ├── auth.json
│   └── dashboard.json
├── zh/
│   ├── common.json
│   └── ...''')
add_answer('2. 按需加载：', indent=False)
add_code('''i18n.use(initReactI18next).init({
  lng: 'zh',
  fallbackLng: 'en',
  ns: ['common', 'auth'],
  defaultNS: 'common',
  backend: {
    loadPath: '/locales/{{lng}}/{{ns}}.json'
  }
});''')
add_answer('3. 组件使用：', indent=False)
add_code("const { t } = useTranslation('common');\nreturn <button>{t('submit')}</button>;")
add_answer('SaaS 注意事项：', indent=False)
add_answer('· 租户可配置语言偏好')
add_answer('· 日期 / 货币 / 数字格式按 locale 处理')
add_answer('· RTL 语言支持（阿拉伯语）')
add_answer('· 消息文件版本控制，缺失 key 时 fallback 到默认语言')

add_question('Q17 前端如何做权限控制？', '核心')
add_answer('三级权限控制：', indent=False)
add_answer('① 路由级：', indent=False)
add_code('''// 路由守卫
const requireAuth = (to, from, next) => {
  if (!isAuthenticated()) {
    return next('/login');
  }
  if (to.meta.requiresAdmin && !isAdmin()) {
    return next('/403');
  }
  next();
};''')
add_answer('② 组件级：', indent=False)
add_code("// 条件渲染\n{hasPermission('users:delete') && (\n  <Button danger>删除</Button>\n)}")
add_answer('③ 按钮级：', indent=False)
add_code('''// 指令式（Vue）
<button v-permission="'users:write'">编辑</button>

// 组件式（React）
<Authorize permission="users:write">
  <Button>编辑</Button>
</Authorize>''')
add_answer('数据来源：从 JWT Claims 或 API 获取用户权限列表，存储在 Zustand / Redux 中。')

add_question('Q18 大型表格 / 列表渲染如何优化？', '核心')
add_flow('核心思路：只渲染可见区域')
add_answer('方案 1：虚拟滚动（Virtual Scrolling）', indent=False)
add_code('''import { FixedSizeList } from 'react-window';

const Row = ({ index, style }) => (
  <div style={style}>{data[index].name}</div>
);

<FixedSizeList
  height={400}
  itemCount={10000}
  itemSize={35}
  width="100%"
>
  {Row}
</FixedSizeList>;''')
add_answer('方案 2：分页 + 无限加载', indent=False)
add_answer('· 首屏加载 20-50 条')
add_answer('· 滚动到底部自动加载下一页')
add_answer('· 配合骨架屏（Skeleton）提升体验')
add_answer('方案 3：Web Worker', indent=False)
add_answer('· 数据排序 / 过滤在 Worker 中处理，不阻塞主线程')
add_answer('性能指标：', indent=False)
add_answer('· 渲染行数：虚拟滚动控制在 20-30 行')
add_answer('· 滚动帧率：保持 60fps')
add_answer('· 内存占用：及时销毁离屏组件')

add_question('Q19 WebSocket 长连接的断线重连策略？', '重要')
add_flow('核心：指数退避 + 心跳检测 + 离线消息补偿')
add_code('''class WebSocketManager {
  private maxRetries = 5;
  private retryCount = 0;
  
  connect() {
    this.ws = new WebSocket(this.url);
    
    this.ws.onopen = () => {
      this.retryCount = 0;
      this.startHeartbeat();
    };
    
    this.ws.onclose = () => {
      this.stopHeartbeat();
      this.reconnect();
    };
  }
  
  reconnect() {
    if (this.retryCount >= this.maxRetries) {
      this.notifyUser('连接失败，请检查网络');
      return;
    }
    // 指数退避：1s, 2s, 4s, 8s, 16s
    const delay = Math.pow(2, this.retryCount) * 1000;
    this.retryCount++;
    setTimeout(() => this.connect(), delay);
  }
  
  startHeartbeat() {
    this.heartbeatInterval = setInterval(() => {
      this.ws?.send(JSON.stringify({ type: 'ping' }));
    }, 30000);
  }
  
  onReconnect() {
    const lastMsgId = this.getLastMessageId();
    fetch(`/api/messages?after=${lastMsgId}`)
      .then(res => res.json())
      .then(msgs => this.renderMessages(msgs));
  }
}''')
add_answer('关键策略：', indent=False)
add_answer('· 指数退避：避免频繁重连压垮服务端')
add_answer('· 心跳检测：30s 间隔，3 次无响应判定断线')
add_answer('· 离线消息补偿：重连后拉取离线期间的消息')

# ===== 第四章 =====
add_heading('四、数据库')

add_question('Q20 SQL 慢查询如何排查与优化？', '核心')
add_answer('排查步骤：', indent=False)
add_answer('① 定位慢查询：开启慢查询日志（slow_query_log），或使用 APM 工具')
add_answer('② EXPLAIN 分析：查看执行计划')
add_code("EXPLAIN ANALYZE \nSELECT * FROM users \nWHERE tenant_id = 1 AND status = 'active';")
add_answer('③ 分析执行计划：', indent=False)
add_answer('· seq scan（全表扫描）→ 需要加索引')
add_answer('· index scan → 正常')
add_answer('· nested loop → 检查连接条件')
add_answer('· rows 过大 → 查询范围太宽')
add_answer('优化手段：', indent=False)
add_answer('① 索引优化：', indent=False)
add_answer('· 复合索引：(tenant_id, status)')
add_answer('· 覆盖索引：包含查询所需的所有列')
add_answer('· 避免在索引列上做函数运算')
add_answer('② 查询重写：', indent=False)
add_answer('· SELECT * → 只选需要的列')
add_answer('· 子查询 → JOIN')
add_answer('· OR 条件 → UNION')
add_answer('③ 分页优化：游标分页代替 OFFSET', indent=False)
add_code('''-- 差：OFFSET 大时性能差
SELECT * FROM users ORDER BY id LIMIT 20 OFFSET 10000;

-- 好：游标分页
SELECT * FROM users WHERE id > 10000 ORDER BY id LIMIT 20;''')
add_answer('④ 读写分离：读操作走从库，减轻主库压力')
add_answer('⑤ 缓存：热点数据缓存到 Redis')

add_question('Q21 何时选择 NoSQL？SaaS 中 MongoDB / Redis / Elasticsearch 各承担什么？', '重要')
add_answer('选择 NoSQL 的场景：', indent=False)
add_answer('· 数据结构不固定、频繁变更（JSONB / MongoDB）')
add_answer('· 高并发读写、缓存场景（Redis）')
add_answer('· 全文检索、日志分析（Elasticsearch）')
add_answer('· 海量数据存储、宽表查询（Cassandra / HBase）')
add_answer('SaaS 中的分工：', indent=False)
add_table(
    ['数据库', '角色', 'SaaS 场景'],
    [
        ['MongoDB', '文档存储', '租户配置、日志、非结构化数据'],
        ['Redis', '缓存 / 队列', 'Session、速率限制、排行榜、分布式锁'],
        ['Elasticsearch', '全文检索', '全局搜索、日志分析、操作审计'],
    ]
)

add_question('Q22 数据库迁移策略？零停机怎么做？', '核心')
add_answer('零停机迁移四步法：', indent=False)
add_flow('''步骤 1：扩展阶段（向前兼容）
→ 新加字段/表，旧字段保留
→ 应用同时写新旧字段
步骤 2：双写阶段
→ 应用同时写新旧表
→ 旧数据逐步迁移到新表（后台任务）
步骤 3：切换读路径
→ 读操作切换到新表
→ 监控数据一致性
步骤 4：清理阶段
→ 停止写旧表
→ 删除旧字段/表''')
add_answer('工具推荐：', indent=False)
add_answer('· Liquibase / Flyway：版本化迁移脚本')
add_answer('· pt-online-schema-change / gh-ost：MySQL 在线 DDL')
add_answer('· pg_partman：PostgreSQL 分区表管理')
add_answer('注意事项：', indent=False)
add_answer('· 大表 ALTER TABLE 使用在线 DDL 工具')
add_answer('· 迁移前备份，准备回滚方案')
add_answer('· 灰度发布，先切 5% 流量验证')

# ===== 第五章 =====
add_heading('五、DevOps 与云原生')

add_question('Q23 设计 CI/CD 流程？', '核心')
add_flow('代码推送 → 代码检查 → 单元测试 → 构建镜像 → 安全扫描 → 部署测试环境 → 集成测试 → 部署生产 → 灰度发布 → 全量发布')
add_answer('关键原则：', indent=False)
add_answer('· 每个阶段有明确的门禁（Gate）')
add_answer('· 失败自动回滚')
add_answer('· 部署可追溯（commit hash 关联）')
add_answer('· 审批环节：生产部署需人工审批')
add_answer('推荐工具栈：', indent=False)
add_answer('· CI：GitHub Actions / GitLab CI / Jenkins')
add_answer('· 容器：Docker + Docker Compose')
add_answer('· 编排：Kubernetes / Docker Swarm')
add_answer('· 部署：ArgoCD / Flux（GitOps）')
add_answer('· 监控：Prometheus + Grafana')

add_question('Q24 零停机部署怎么做？', '核心')
add_answer('方案 1：滚动更新（Rolling Update）', indent=False)
add_code('''strategy:
  type: RollingUpdate
  rollingUpdate:
    maxUnavailable: 1    # 最多 1 个 Pod 不可用
    maxSurge: 1          # 最多额外创建 1 个 Pod''')
add_answer('方案 2：蓝绿部署（Blue-Green）', indent=False)
add_flow('Blue（当前版本） ← 100% 流量\nGreen（新版本） ← 0% 流量\n部署 Green → 测试验证 → 切换流量到 Green → 观察 → 退役 Blue')
add_answer('方案 3：金丝雀发布（Canary）', indent=False)
add_flow('100% Blue → 95% Blue + 5% Green（金丝雀）→ 90% Blue + 10% Green → ... → 0% Blue + 100% Green')
add_answer('关键组件：', indent=False)
add_answer('· 健康检查：Readiness Probe 确保 Pod 就绪后再加入服务')
add_answer('· 优雅关闭：PreStop Hook 等待正在处理的请求完成')
add_answer('· 流量切换：Service Mesh（Istio）或 Ingress 控制')
add_answer('· 回滚：一键回滚到上一版本')

add_question('Q25 如何设计 SaaS 的 API 网关？', '核心')
add_flow('核心职责：路由 · 鉴权 · 限流 · 日志 · 协议转换 · 熔断')
add_answer('推荐方案：Kong / APISIX / AWS API Gateway', indent=False)
add_answer('功能架构：', indent=False)
add_flow('''客户端
    │
┌───▼───┐
│ API 网关 │
├───────┤
│ · 路由    │
│ · 鉴权    │ ← JWT 验证、OAuth2
│ · 限流    │ ← 按租户/IP限流
│ · 日志    │ ← 结构化日志
│ · 熔断    │ ← 服务降级
└───┬───┘
┌───┼───┐
▼   ▼   ▼
用户服务 订单服务 通知服务 报表服务''')
add_answer('关键配置（Kong 示例）：', indent=False)
add_code('''plugins:
  - name: jwt
    config:
      claims_to_verify: ['exp']
  - name: rate-limiting
    config:
      minute: 100
      policy: redis
  - name: request-transformer
    config:
      add:
        headers: ['X-Tenant-Id: $(tenant_id)']''')

# ===== 第六章 =====
add_heading('六、系统设计题')

add_question('Q26 设计一个在线协作文档系统（类 Notion）', '高阶')
add_flow('''客户端 (React + CRDT)
        │ WebSocket
┌───────▼───────┐
│   协作服务     │
│  (CRDT 引擎)  │
└───────┬───────┘
┌────┬──┼──┬────┐
▼    ▼  ▼    ▼
文档 权限 存储 搜索
服务 服务 (S3) (ES)''')
add_answer('核心设计：', indent=False)
add_answer('1. 实时协作：CRDT（Conflict-free Replicated Data Types）', indent=False)
add_answer('· Yjs / Automerge 实现文档状态同步')
add_answer('· 操作合并自动解决冲突，无需中心协调器')
add_answer('2. 文档模型：Block-based 结构', indent=False)
add_code('''{
  "blocks": [
    { "id": "1", "type": "heading", "content": "标题" },
    { "id": "2", "type": "paragraph", "content": "正文" },
    { "id": "3", "type": "image", "src": "..." }
  ]
}''')
add_answer('3. 版本历史：定期快照 + 操作日志，支持时间线回溯')
add_answer('4. 权限模型：文档级 + 块级权限（所有者、编辑者、评论者、查看者）')
add_answer('5. 搜索：Elasticsearch 全文检索，支持高级过滤')

add_question('Q27 设计一个 SaaS 平台的使用量计量系统', '高阶')
add_flow('''微服务 (API/存储)
        │
┌───────▼───────┐
│   事件采集     │
│   (Kafka)     │
└───────┬───────┘
        │
┌───────▼───────┐
│   聚合服务     │
│   (Flink)     │
└───────┬───────┘
┌────┬──┼──┬────┐
▼    ▼  ▼    ▼
实时 每日 告警  计费
计量 报表       可视化''')
add_answer('核心设计：', indent=False)
add_answer('1. 事件采集：', indent=False)
add_code('''{
  "tenant_id": "t-123",
  "event_type": "api_call",
  "resource": "users",
  "action": "create",
  "timestamp": "2024-01-01T00:00:00Z",
  "metadata": { "user_id": "u-456" }
}''')
add_answer('2. 实时聚合（Flink / Kafka Streams）：', indent=False)
add_answer('· 按租户 + 指标类型 + 时间窗口聚合')
add_answer('· 窗口：1分钟（实时告警）、1小时（仪表盘）、1天（账单）')
add_answer('3. 防作弊：', indent=False)
add_answer('· 事件签名校验，防止伪造')
add_answer('· 异常检测：突增、突降告警')
add_answer('· 去重：同一事件 ID 只计一次')
add_answer('4. 计费触发：用量超限 → 触发告警 → 暂停服务 / 扣费 → 月底生成账单')

# ===== 第七章 =====
add_heading('七、算法与编码')

add_question('Q28 实现 LRU Cache', '核心')
add_answer('核心思路：哈希表 + 双向链表，get O(1)，put O(1)', indent=False)
add_code('''class LRUCache {
  private capacity: number;
  private cache: Map<number, number>;
  
  constructor(capacity: number) {
    this.capacity = capacity;
    this.cache = new Map();
  }
  
  get(key: number): number {
    if (!this.cache.has(key)) return -1;
    // 移到末尾（最近使用）
    const value = this.cache.get(key)!;
    this.cache.delete(key);
    this.cache.set(key, value);
    return value;
  }
  
  put(key: number, value: number): void {
    if (this.cache.has(key)) {
      this.cache.delete(key);
    }
    this.cache.set(key, value);
    
    if (this.cache.size > this.capacity) {
      // 删除最久未使用的（Map 头部）
      const oldestKey = this.cache.keys().next().value;
      this.cache.delete(oldestKey);
    }
  }
}''')

add_question('Q29 合并 K 个有序链表', '重要')
add_answer('核心思路：最小堆（优先队列），复杂度 O(N log K)', indent=False)
add_code('''function mergeKLists(lists: ListNode[]): ListNode | null {
  const heap = new MinHeap((a, b) => a.val - b.val);
  
  // 初始化：每个链表头部入堆
  for (const list of lists) {
    if (list) heap.push(list);
  }
  
  const dummy = new ListNode(0);
  let current = dummy;
  
  while (!heap.isEmpty()) {
    const node = heap.pop()!;
    current.next = node;
    current = current.next;
    
    if (node.next) {
      heap.push(node.next);
    }
  }
  
  return dummy.next;
}''')
add_answer('复杂度：O(N log K)，N 为总节点数，K 为链表数')

# ===== 第八章 =====
add_heading('八、软技能与场景题')

add_question('Q30 线上突发故障如何排查？', '核心')
add_flow('排查流程：止血 → 定位 → 修复 → 复盘')
add_answer('1. 止血（5 分钟内）：', indent=False)
add_answer('· 检查监控面板：CPU、内存、QPS、错误率')
add_answer('· 查看最新部署：是否刚发版？→ 立即回滚')
add_answer('· 检查依赖服务：数据库、Redis、第三方 API 是否正常')
add_answer('· 限流 / 降级：保护核心功能')
add_answer('2. 定位（30 分钟内）：', indent=False)
add_answer('· 查看日志：错误堆栈、慢查询')
add_answer('· 检查数据库连接池：是否连接耗尽')
add_answer('· 查看网络：带宽是否打满')
add_answer('· 复现问题：最小化复现步骤')
add_answer('3. 修复：', indent=False)
add_answer('· Hotfix → 灰度发布 → 全量')
add_answer('· 无法立即修复 → 临时方案（降级 / 缓存）')
add_answer('4. 复盘：', indent=False)
add_answer('· 时间线梳理：什么时间发生、什么时间发现、什么时间修复')
add_answer('· 根因分析：5 Why 法')
add_answer('· 改进措施：监控告警优化、容量规划、应急预案')

add_question('Q31 如何评估一个 SaaS 需求的技术可行性？', '重要')
add_flow('评估维度：技术 · 成本 · 风险 · 时间')
add_answer('评估框架：', indent=False)
add_answer('1. 需求拆解：将需求拆解为用户故事，识别核心功能 vs 锦上添花')
add_answer('2. 技术调研：', indent=False)
add_answer('· 是否有现成方案（开源 / 第三方 SDK）？')
add_answer('· 技术风险点在哪里？')
add_answer('· 是否需要新技术栈？')
add_answer('3. 成本评估：', indent=False)
add_answer('· 开发成本：人天估算')
add_answer('· 基础设施成本：服务器、存储、带宽')
add_answer('· 第三方服务成本：API 调用费')
add_answer('4. 风险评估：', indent=False)
add_answer('· 数据安全：是否符合 GDPR / 等保？')
add_answer('· 性能：预计 QPS 是否在承受范围内？')
add_answer('· 兼容性：是否影响现有功能？')
add_answer('5. 时间评估：', indent=False)
add_answer('· MVP 版本：2-4 周')
add_answer('· 完整版：6-12 周')
add_answer('6. 输出：技术评估报告（含架构草图 + 风险评估 + 时间线）')

# ===== 附录 =====
add_heading('附录：备考 Checklist')
add_checklist([
    '多租户架构三种模式及优缺点',
    'JWT 双 Token 刷新机制',
    'RBAC 权限系统设计',
    '消息队列幂等消费',
    '虚拟滚动性能优化',
    'SQL 慢查询排查流程',
    '零停机部署方案',
    'API 网关核心功能',
    '2-3 个个人项目案例（STAR 法）',
    '系统设计题口头表达练习',
])

# 页脚
doc.add_paragraph()
p = doc.add_paragraph()
p.alignment = WD_ALIGN_PARAGRAPH.CENTER
run = p.add_run('— 全文完 · 共 31 题 —')
run.font.size = Pt(9)
run.font.color.rgb = RGBColor(153, 153, 153)
p.paragraph_format.first_line_indent = None

# ===== 保存 =====
output_path = r'E:\WORKSPACE\WorkSurface\SaaS全栈开发工程师面试题与参考答案.docx'
doc.save(output_path)
print(f'文档已保存到: {output_path}')