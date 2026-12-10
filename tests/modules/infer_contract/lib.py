# R17（selfhost6）回归锚点：跨模块导出面类型收敛。
# lib.py 作为非入口模块参与 build 的静态契约检查（contract_mode 默认开）：
# 导出函数的形参/返回类型必须完整，否则编译失败。
#  ① 条件分支里首次赋值的变量要参与分支合并/返回类型推断
#     （hoist 预扫描的 unknown 占位不能毒化合并）；
#  ② 无标注形参函数被调用点回填后要重查收敛，生成器表达式的元素类型
#     不能停在 Generator[unknown]。
# 基线 8d32edfc：first_token/tag_all 返回类型为 unknown → 契约错误。


def first_token(text: str):
    for i in range(0, len(text)):
        if text[i] == ' ':
            token = text[0:i]
            break
    else:
        raise ValueError('no space')
    return token


def pick(xs):
    return xs


def tag_all(words):
    out = []
    out.extend(w + '!' for w in pick(words))
    return out


def use():
    # 内部调用点：把 tag_all 的未标注形参回填成 list[str]，触发重查。
    return tag_all(['a'])
