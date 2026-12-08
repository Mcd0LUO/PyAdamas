# logging 0.952：%-格式化参数 + basicConfig(filename=)（写到文件、append 语义）。
import logging

logging.basicConfig(level=logging.INFO)
logging.info("hi %s", 1)
logging.warning("w %s %s", "a", 2)

lg = logging.getLogger("m")
lg.info("v=%s", 3)
lg.debug("hidden %s", 4)

# 文件输出（append 模式）：两次 basicConfig 指向同一文件，应有两行
logging.basicConfig(filename="/tmp/pa_logging_test.log", filemode="w", level=logging.INFO)
logging.info("file %s", 10)
logging.info("file %s %s", 11, 12)
print("done")

# --- expect ---
# INFO:root:hi 1
# WARNING:root:w a 2
# INFO:m:v=3
# done
