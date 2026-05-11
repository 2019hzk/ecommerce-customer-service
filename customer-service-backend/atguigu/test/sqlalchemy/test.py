from sqlalchemy import create_engine, select, String
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, Session


# ==========================================
# 1. 定义模型 (Model)
# ==========================================
class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(50))


# ==========================================
# 2. 最小测试 (Main)
# ==========================================
if __name__ == "__main__":
    # 创建内存数据库引擎 (最简单，无需额外安装驱动)
    # 如果想看底层生成的 SQL 语句，可以把 echo 改为 True
    engine = create_engine("mysql+pymysql://root:root@127.0.0.1:3306/test_db", echo=True)

    # 在数据库中建表
    Base.metadata.create_all(engine)

    # 打开一个会话 (Session) 开始操作
    with Session(engine) as session:
        # # --- [增] ---
        # user1 = User(name="张三")
        # session.add(user1)
        # session.commit()  # 提交到数据库
        # print("✅ 数据写入成功！")

        # --- [查] ---
        # 构造查询语句：SELECT * FROM users WHERE name = '张三'
        stmt = select(User).where(User.name == "张三")

        # 执行查询并获取第一个结果
        # result_user = session.scalars(stmt).first()
        result_user = session.execute(stmt)
        print("result",result_user.scalar_one_or_none().state_json)
        # print(f"🔍 查询结果: ID = {result_user.id}, 姓名 = {result_user.name}")