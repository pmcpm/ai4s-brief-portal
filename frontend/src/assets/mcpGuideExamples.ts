export const guideExamples = {
  "example1": {
    "title": "用自然语言查询",
    "steps": [
      {
        "label": "提问",
        "value": "比较两个演示地区的登记量"
      },
      {
        "label": "内联结果",
        "value": "甲地区 48 条 · 乙地区 35 条"
      },
      {
        "label": "核对与复用",
        "value": "查看查询与数据表，导出 CSV"
      }
    ]
  },
  "example2": {
    "title": "展开工作台",
    "steps": [
      {
        "label": "地理分布",
        "value": "点选地区查看登记量"
      },
      {
        "label": "统计趋势",
        "value": "选择月、季或年"
      },
      {
        "label": "行业矩阵",
        "value": "按地区对比行业分布"
      }
    ]
  },
  "example3": {
    "title": "将收藏用于下一问",
    "steps": [
      {
        "label": "记录检索",
        "value": "收藏「材料数据集样例」"
      },
      {
        "label": "调研篮",
        "value": "勾选记录"
      },
      {
        "label": "对话",
        "value": "挂载到下轮对话"
      }
    ]
  },
  "example4": {
    "title": "从收藏整理报告",
    "steps": [
      {
        "label": "调研篮",
        "value": "选择两条虚构登记记录"
      },
      {
        "label": "分析动作",
        "value": "让 Agent 对比 DataIP"
      },
      {
        "label": "结果",
        "value": "生成含来源的对比报告"
      }
    ]
  },
  "codex": {
    "title": "Codex 流式 HTTP 配置",
    "steps": [
      {
        "label": "名称",
        "value": "ai4s_brief"
      },
      {
        "label": "服务地址",
        "value": "https://portal.example.org/mcp"
      },
      {
        "label": "标头",
        "value": "Authorization: Bearer <个人密钥>"
      }
    ]
  },
  "cc": {
    "title": "Claude Code 终端接入",
    "steps": [
      {
        "label": "复制命令",
        "value": "claude mcp add --transport http …"
      },
      {
        "label": "确认接入",
        "value": "查看连接状态"
      }
    ]
  },
  "agyOpen": {
    "title": "Antigravity 配置入口",
    "steps": [
      {
        "label": "设置",
        "value": "打开已安装插件"
      },
      {
        "label": "MCP Servers",
        "value": "定位 MCP 配置文件"
      }
    ]
  },
  "agyJson": {
    "title": "Antigravity 配置示例",
    "steps": [
      {
        "label": "mcpServers",
        "value": "添加 ai4s-dataip"
      },
      {
        "label": "URL",
        "value": "https://portal.example.org/mcp"
      },
      {
        "label": "headers",
        "value": "Authorization: Bearer <个人密钥>"
      }
    ]
  },
  "wbAdd": {
    "title": "WorkBuddy 自定义连接器",
    "steps": [
      {
        "label": "连接器",
        "value": "添加 MCP"
      },
      {
        "label": "JSON",
        "value": "复制界面生成的 HTTP 配置"
      }
    ]
  },
  "wbTrust": {
    "title": "WorkBuddy 启用连接器",
    "steps": [
      {
        "label": "已保存连接器",
        "value": "选择对应名称"
      },
      {
        "label": "信任并启用",
        "value": "返回聊天验证连接"
      }
    ]
  },
  "dshInstall": {
    "title": "DeepSeek Harness 配置入口",
    "steps": [
      {
        "label": "前置插件",
        "value": "dsh-mcp-skill-manager"
      },
      {
        "label": "插件配置",
        "value": "打开 MCP 管理"
      }
    ]
  },
  "dshConfig": {
    "title": "DeepSeek Harness YAML 示例",
    "steps": [
      {
        "label": "transport",
        "value": "streamable-http"
      },
      {
        "label": "url",
        "value": "https://portal.example.org/mcp"
      },
      {
        "label": "headers",
        "value": "Authorization: Bearer <个人密钥>"
      }
    ]
  }
}
