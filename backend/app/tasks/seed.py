from __future__ import annotations

"""Seed ITutor with demo users and Python learning content.

Run:  python -m app.tasks.seed
"""

import asyncio
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import Base, SessionLocal, engine
from app.core.security import hash_password
from app.models.course import EvaluationRubric, KnowledgePoint, Question
from app.models.user import User, UserLearningPreference


def _q(**kw) -> Question:
    return Question(**kw)


COURSE_SEED = [
    {
        "title": "Python 编程基础",
        "slug": "python-basics",
        "description": "从变量、函数到数据结构，建立扎实的 Python 编程基础，并通过对话式练习真正理解每一个概念。",
        "cover_color": "#5267E8",
        "cover_emoji": "🐍",
        "level": "beginner",
        "class_name": "2024级计算机1班",
        "objective": "掌握 Python 核心语法与编程思维，能够解释并应用函数、容器与递归。",
        "chapters": [
            {
                "title": "第 1 章 Python 基础语法",
                "description": "变量、数据类型与基本运算",
                "order_index": 1,
                "knowledge_points": [
                    {
                        "title": "变量与对象的关系",
                        "summary": "Python 中变量名指向对象，赋值是将名字绑定到对象，而不是把值放进变量。",
                        "content": "在 Python 中，变量不是装值的盒子，而是指向对象的标签。\n执行 a = [1, 2] 时，先在内存中创建列表对象 [1, 2]，再让名字 a 指向它。\n执行 b = a 时，b 指向同一个对象，因此通过 b 修改对象内部状态会影响 a。\n只有当 b 被重新赋值（b = [...]）时，b 才改指向新的对象。",
                        "learning_objective": "理解变量名、对象与赋值之间的关系",
                        "difficulty": 2,
                        "estimated_minutes": 15,
                        "order_index": 1,
                        "key_concepts": "变量名,对象,赋值,引用",
                        "questions": [
                            {
                                "prompt": "Python 中 `a = [1, 2, 3]` 和 `b = a` 之后，执行 `b.append(4)`，打印 `a` 会得到什么？为什么？",
                                "question_type": "concept",
                                "difficulty": 2,
                                "reference_answer": "输出 [1, 2, 3, 4]。因为 a 和 b 指向同一个列表对象，b.append 修改的是对象本身，所以通过 a 看到的内容也变了。",
                                "rubric": "答出输出 [1,2,3,4] 并说明 a、b 指向同一对象（引用同一对象）即可。",
                                "hint_l1": "关注 a 和 b 是否指向同一个列表对象。",
                                "hint_l2": "赋值 b = a 并没有复制列表，只是让 b 指向 a 指向的对象。",
                                "hint_l3": "append 是就地修改对象的方法，它不会创建新列表。",
                                "common_misconception": "认为 b = a 会复制一份列表，所以 b 的修改不会影响 a。",
                            },
                            {
                                "prompt": "阅读代码：\n```python\na = [1, 2]\nb = a\nb = [3, 4]\nprint(a, b)\n```\n输出是什么？请说明原因。",
                                "question_type": "application",
                                "difficulty": 3,
                                "reference_answer": "输出 [1, 2] [3, 4]。b = [3, 4] 是重新赋值，让 b 指向新对象，a 仍指向原来的 [1, 2]。",
                                "rubric": "区分重新绑定变量名与修改对象。",
                                "hint_l1": "注意这一行是 b = [3, 4]，而不是 b.append。",
                                "hint_l2": "重新赋值会让变量名指向新对象，原来的对象不受影响。",
                                "hint_l3": "b = [3, 4] 创建了新列表并让 b 指向它，a 的指向没有变化。",
                                "common_misconception": "认为 a 也会变成 [3, 4]。",
                            },
                            {
                                "prompt": "如果换一种写法：`a = (1, 2, 3)`，`b = a`，然后尝试 `b.append(4)`，会发生什么？这说明了变量名/对象关系中的什么规律？",
                                "question_type": "transfer",
                                "difficulty": 4,
                                "reference_answer": "会抛出 AttributeError，因为元组是不可变对象，没有 append 方法。这仍然说明变量名指向对象；可变与不可变只影响对象本身能否被修改，不改变引用关系。",
                                "rubric": "指出元组不可变导致没有 append，并联系到引用关系。",
                                "hint_l1": "元组和列表的关键区别是什么？",
                                "hint_l2": "元组是不可变对象，它没有 append 这样的就地修改方法。",
                                "hint_l3": "不可变影响的是对象值能否改变，但变量名指向对象的规则不变。",
                                "common_misconception": "认为 b = a 对元组来说会复制对象。",
                            },
                        ],
                    },
                    {
                        "title": "字符串与类型转换",
                        "summary": "字符串不可变，常用类型转换方法与 f-string。",
                        "content": "Python 字符串是不可变序列。upper()、strip() 等方法返回新字符串，不会修改原字符串。\n整数与字符串之间可以使用 int()、str() 转换，但遇到无法解析的内容会抛出 ValueError。",
                        "learning_objective": "理解字符串不可变性与类型转换",
                        "difficulty": 1,
                        "estimated_minutes": 10,
                        "order_index": 2,
                        "key_concepts": "字符串,不可变,类型转换,f-string",
                        "questions": [
                            {
                                "prompt": "执行 `s = 'hello'`，然后 `s.upper()`，此时 `s` 是什么？为什么？",
                                "question_type": "concept",
                                "difficulty": 1,
                                "reference_answer": "s 仍然是 'hello'。字符串是不可变对象，upper() 返回一个新字符串，原对象不会被修改。",
                                "rubric": "说明字符串不可变、结果需要重新赋值。",
                                "hint_l1": "想想 upper() 有没有修改原字符串。",
                                "hint_l2": "字符串是不可变对象，方法返回新的字符串。",
                                "hint_l3": "要让结果生效需要写 s = s.upper()。",
                                "common_misconception": "认为调用 s.upper() 会直接改变 s。",
                            },
                            {
                                "prompt": "`int('12a')` 会发生什么？如果需要安全处理用户输入，你会怎么做？",
                                "question_type": "transfer",
                                "difficulty": 3,
                                "reference_answer": "会抛出 ValueError。可以用 try/except 捕获异常，或先校验字符串是否为纯数字。",
                                "rubric": "答出 ValueError 并给出处理方式。",
                                "hint_l1": "'12a' 能否被解析为整数？",
                                "hint_l2": "int() 解析失败会抛出 ValueError。",
                                "hint_l3": "使用 try/except ValueError 或 str.isdigit() 进行校验。",
                                "common_misconception": "认为 int('12a') 会返回 12。",
                            },
                        ],
                    },
                ],
            },
            {
                "title": "第 2 章 函数与作用域",
                "description": "函数定义、参数传递与返回值",
                "order_index": 2,
                "knowledge_points": [
                    {
                        "title": "函数参数传递机制",
                        "summary": "参数传递是对象引用的传递，可变对象的就地修改会影响外部。",
                        "content": "调用函数时，实参对象被绑定到形参名字上，传递的是对象引用（引用传递的是对象本身）。\n如果函数内部对形参进行就地修改（如 append），外部同一个对象会变化；\n如果函数内部对形参重新赋值，只会改变形参的指向，不影响外部。\nPython 中一切参数传递都遵循这一规则，不存在 C 语言意义上的指针传递。",
                        "learning_objective": "理解 Python 函数参数传递是对象引用的传递，能区分就地修改与重新赋值",
                        "difficulty": 3,
                        "estimated_minutes": 20,
                        "order_index": 1,
                        "key_concepts": "参数传递,可变对象,引用,就地修改,重新赋值",
                        "questions": [
                            {
                                "prompt": "阅读代码：\n```python\ndef change(items):\n    items.append(100)\n\ndata = [1, 2, 3]\nchange(data)\nprint(data)\n```\n最终输出是什么？为什么？",
                                "question_type": "concept",
                                "difficulty": 2,
                                "reference_answer": "输出 [1, 2, 3, 100]。形参 items 和实参 data 指向同一个列表对象，append 就地修改该对象，所以外面的 data 也发生了变化。",
                                "rubric": "答出 [1,2,3,100] 并说明 items 与 data 指向同一对象。",
                                "hint_l1": "调用 change(data) 时，items 和 data 是什么关系？",
                                "hint_l2": "它们指向同一个列表对象，append 修改的是对象本身。",
                                "hint_l3": "函数返回后 data 仍指向那个被修改过的列表。",
                                "common_misconception": "认为函数内部修改变量不会影响外部，因此输出仍为 [1, 2, 3]。",
                            },
                            {
                                "prompt": "把函数改成下面这样：\n```python\ndef change(items):\n    items = [9, 9]\n\ndata = [1, 2, 3]\nchange(data)\nprint(data)\n```\n输出是什么？和上一题有什么本质区别？",
                                "question_type": "application",
                                "difficulty": 3,
                                "reference_answer": "输出 [1, 2, 3]。items = [9, 9] 是重新赋值，让形参 items 指向新对象，不影响外部 data 指向的列表。区别在于：就地修改对象 vs 重新绑定变量名。",
                                "rubric": "答出 [1,2,3] 并区分重新赋值与就地修改。",
                                "hint_l1": "这一行是对列表操作，还是对变量名重新赋值？",
                                "hint_l2": "items = [9, 9] 只是让 items 指向新对象。",
                                "hint_l3": "重新赋值不会改变 data 指向的对象。",
                                "common_misconception": "认为 items = [9, 9] 会修改原来那个列表。",
                            },
                            {
                                "prompt": "有同学说：'Python 中所有参数传递都等同于 C 语言的指针传递。' 你同意吗？请结合可变对象和不可变对象说明理由。",
                                "question_type": "transfer",
                                "difficulty": 4,
                                "reference_answer": "这个说法不准确。Python 传递的是对象引用，但不存在指针运算和取地址；对于不可变对象（如 int、str），函数内无法修改外部变量；对于可变对象，通过方法可以就地修改。更准确的表述是'对象引用传递'。",
                                "rubric": "指出与 C 指针传递的差异，并区分可变/不可变对象。",
                                "hint_l1": "C 语言指针可以做什么，Python 参数能做什么？",
                                "hint_l2": "Python 不能对参数做指针算术，也不能通过参数修改外部的不可变对象。",
                                "hint_l3": "准确说法是对象引用传递：可变对象可能被就地修改，不可变对象不会。",
                                "common_misconception": "认为 Python 参数传递与 C 指针传递完全等价。",
                            },
                            {
                                "prompt": "定义一个函数 `def add(x): x += 1`，分别传入整数 `n = 5` 和列表 `lst = [5]`，调用后外部的 n 和 lst 分别是什么？",
                                "question_type": "application",
                                "difficulty": 3,
                                "reference_answer": "n 仍为 5，因为整数不可变，x += 1 是重新赋值；lst 中的元素变为 6，因为列表可变，+= 会就地扩展/修改列表。",
                                "rubric": "区分不可变对象的重新绑定与可变对象的就地修改。",
                                "hint_l1": "整数和列表在执行 += 时的行为一样吗？",
                                "hint_l2": "整数不可变，+= 会创建新对象并让 x 指向它。",
                                "hint_l3": "列表的 += 就地修改列表内容，因此外部 lst 会变化。",
                                "common_misconception": "认为 n 也会变成 6。",
                            },
                        ],
                    },
                    {
                        "title": "函数的返回值与作用域",
                        "summary": "return 结束函数并返回对象；局部变量与全局变量的区别。",
                        "content": "函数中的 return 语句会立即结束函数并把对象返回给调用者。\n没有 return 的函数返回 None。\n函数内部定义的变量是局部变量，在函数外部不可访问。",
                        "learning_objective": "理解返回值与作用域的基本规则",
                        "difficulty": 2,
                        "estimated_minutes": 15,
                        "order_index": 2,
                        "key_concepts": "return,作用域,局部变量,None",
                        "questions": [
                            {
                                "prompt": "函数里写了 `return`，但后面还有 `print('done')`，这个 print 会执行吗？为什么？",
                                "question_type": "concept",
                                "difficulty": 1,
                                "reference_answer": "不会执行。return 会立即结束函数并返回结果，后面的语句被跳过。",
                                "rubric": "答出 return 会立即结束函数。",
                                "hint_l1": "return 之后函数还会继续执行吗？",
                                "hint_l2": "return 会立刻结束函数。",
                                "hint_l3": "位于 return 之后的代码不会被执行。",
                                "common_misconception": "认为 return 之后代码仍会执行。",
                            }
                        ],
                    },
                ],
            },
            {
                "title": "第 3 章 递归与复杂度",
                "description": "递归思想、边界条件与常见错误",
                "order_index": 3,
                "knowledge_points": [
                    {
                        "title": "递归与边界条件",
                        "summary": "递归需要基准情形与递推关系，否则会无限递归。",
                        "content": "递归函数由基准情形（base case）和递推关系（recursive step）组成。\n缺少基准情形或基准情形无法到达时，会触发 RecursionError。\n递归深度过大时可用迭代或 sys.setrecursionlimit 处理，但更重要的是分析是否适合递归。",
                        "learning_objective": "理解递归的基准情形与递推关系",
                        "difficulty": 3,
                        "estimated_minutes": 20,
                        "order_index": 1,
                        "key_concepts": "递归,基准情形,递归深度,RecursionError",
                        "questions": [
                            {
                                "prompt": "写一个递归的阶乘函数 `fact(n)`，如果缺少 `if n <= 1` 这个判断，会发生什么？为什么？",
                                "question_type": "principle",
                                "difficulty": 3,
                                "reference_answer": "会无限递归直到抛出 RecursionError。因为缺少基准情形，函数无法停止，调用栈会不断加深。",
                                "rubric": "答出 RecursionError 并说明缺少基准情形。",
                                "hint_l1": "递归什么时候会停下来？",
                                "hint_l2": "没有基准情形时，每次调用都会继续递归。",
                                "hint_l3": "最终会超过最大递归深度并抛出 RecursionError。",
                                "common_misconception": "认为函数会自动返回 0。",
                            },
                            {
                                "prompt": "`def f(n): return n * f(n-1)` 中如果 `n` 为负数，会发生什么？如何修复？",
                                "question_type": "application",
                                "difficulty": 3,
                                "reference_answer": "对于负数，n-1 会让参数越来越小，永远无法到达 1，导致 RecursionError。可以在开头判断 n < 0 时抛出 ValueError 或返回 0/1 等约定值。",
                                "rubric": "指出会无限递归，并给出负数情形的处理方式。",
                                "hint_l1": "负数减 1 会越来越小，还能到 1 吗？",
                                "hint_l2": "递归永远不会命中 n <= 1 的基准情形。",
                                "hint_l3": "需要显式处理 n < 0 的情况。",
                                "common_misconception": "认为负数时 n <= 1 会立即成立。",
                            },
                        ],
                    }
                ],
            },
        ],
    },
    {
        "title": "数据结构与算法思维",
        "slug": "data-structures",
        "description": "列表、字典、栈与队列，以及它们背后的复杂度权衡。",
        "cover_color": "#0EA5A4",
        "cover_emoji": "🧠",
        "level": "intermediate",
        "class_name": "2024级计算机1班",
        "objective": "能够为不同场景选择合适的数据结构并分析其复杂度。",
        "chapters": [
            {
                "title": "第 1 章 线性结构",
                "description": "列表与字典的使用与复杂度",
                "order_index": 1,
                "knowledge_points": [
                    {
                        "title": "列表与字典的查找复杂度",
                        "summary": "列表查找是 O(n)，字典平均查找是 O(1)。",
                        "content": "列表通过索引访问是 O(1)，但通过值查找（in）需要线性扫描，是 O(n)。\n字典基于哈希表，平均情况下查找、插入、删除都是 O(1)，但需要键可哈希。",
                        "learning_objective": "理解列表与字典的复杂度差异与适用场景",
                        "difficulty": 2,
                        "estimated_minutes": 15,
                        "order_index": 1,
                        "key_concepts": "列表,字典,复杂度,哈希",
                        "questions": [
                            {
                                "prompt": "判断一个元素是否在列表中，和一个键是否在字典中，哪种更快？为什么？",
                                "question_type": "concept",
                                "difficulty": 2,
                                "reference_answer": "字典更快。列表的 in 需要逐个比较，平均 O(n)；字典通过哈希值直接定位，平均 O(1)。",
                                "rubric": "答出字典更快并说明哈希表原因。",
                                "hint_l1": "列表查找需要从头比较吗？",
                                "hint_l2": "字典用哈希值直接定位桶。",
                                "hint_l3": "列表是 O(n)，字典平均是 O(1)。",
                                "common_misconception": "认为列表的 in 也是 O(1)。",
                            }
                        ],
                    }
                ],
            }
        ],
    },
]


async def seed() -> None:
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with SessionLocal() as db:
        await _seed(db)
        await db.commit()


async def _seed(db: AsyncSession) -> None:
    from app.models.course import Chapter, Course

    # users
    async def ensure_user(username, email, display, role, cls=None, teacher_id=None):
        res = await db.execute(select(User).where(User.username == username))
        u = res.scalar_one_or_none()
        if u is None:
            u = User(
                username=username,
                email=email,
                password_hash=hash_password(username + "123"),
                display_name=display,
                role=role,
                class_name=cls,
                teacher_id=teacher_id,
            )
            db.add(u)
            await db.flush()
            db.add(UserLearningPreference(user_id=u.id))
        return u

    # Personal learning platform: the only account is the learner themselves.
    await ensure_user("student1", "student1@itutor.dev", "小明", "student", None)
    await ensure_user("student2", "student2@itutor.dev", "小红", "student", None)
    await ensure_user("student3", "student3@itutor.dev", "小刚", "student", None)

    for c in COURSE_SEED:
        res = await db.execute(select(Course).where(Course.slug == c["slug"]))
        if res.scalar_one_or_none() is not None:
            continue
        course = Course(
            title=c["title"],
            slug=c["slug"],
            description=c["description"],
            cover_color=c["cover_color"],
            cover_emoji=c["cover_emoji"],
            level=c["level"],
            class_name=c["class_name"],
            objective=c["objective"],
            total_minutes=120,
            owner_teacher_id=None,  # shared/seed content (read-only for learners)
            published=True,
        )
        db.add(course)
        await db.flush()
        for ch in c["chapters"]:
            chapter = Chapter(
                course_id=course.id,
                title=ch["title"],
                description=ch["description"],
                order_index=ch["order_index"],
            )
            db.add(chapter)
            await db.flush()
            for kp in ch["knowledge_points"]:
                qs = kp.pop("questions", [])
                point = KnowledgePoint(
                    chapter_id=chapter.id,
                    course_id=course.id,
                    title=kp["title"],
                    summary=kp["summary"],
                    content=kp["content"],
                    learning_objective=kp["learning_objective"],
                    difficulty=kp["difficulty"],
                    estimated_minutes=kp["estimated_minutes"],
                    order_index=kp["order_index"],
                    key_concepts=kp["key_concepts"],
                )
                db.add(point)
                await db.flush()
                for q in qs:
                    db.add(Question(knowledge_point_id=point.id, **q))
                db.add(
                    EvaluationRubric(
                        knowledge_point_id=point.id,
                        standard_answer=kp["summary"],
                        common_misconceptions=qs[0].get("common_misconception") if qs else None,
                        dimension_descriptors=None,
                    )
                )
    await db.flush()


async def reset_learning_data() -> None:
    """Drop all learner activity (sessions, evaluations, mastery, reports, tasks)
    while keeping users and course content. Used when an old rule-engine bug
    polluted the development database with meaningless evaluations."""
    from sqlalchemy import delete, text

    tables = [
        "learning_evidence",
        "mastery_history",
        "learning_reports",
        "answer_evaluations",
        "knowledge_mastery",
        "learning_tasks",
        "messages",
        "model_usage_logs",
        "learning_sessions",
    ]
    async with engine.begin() as conn:
        for t in tables:
            exists = await conn.scalar(
                text("SELECT count(*) FROM sqlite_master WHERE type='table' AND name=:n"), {"n": t}
            )
            if exists:
                await conn.execute(text(f"DELETE FROM {t}"))
    # reset denormalised counters on users
    from app.models.user import User

    async with SessionLocal() as db:
        res = await db.execute(select(User))
        for u in res.scalars():
            u.current_streak_days = 0
            u.total_learning_seconds = 0
        await db.commit()


async def main(reset: bool = False) -> None:
    await seed()
    if reset:
        await reset_learning_data()
        print("Reset: cleared sessions / evaluations / mastery / reports / tasks.")
    print("Seed completed.")
    print("Demo accounts (password: <username>123):")
    print("  student1 / student2 / student3")


if __name__ == "__main__":
    import sys

    asyncio.run(main(reset="--reset" in sys.argv))
