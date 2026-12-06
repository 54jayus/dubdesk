import pytest

from app.services.text.normalizer import normalize
from app.services.text.numbers import int_to_cn


@pytest.mark.parametrize(
    ("n", "expected"),
    [
        (0, "零"), (7, "七"), (10, "十"), (15, "十五"), (20, "二十"), (101, "一百零一"),
        (110, "一百一十"), (1010, "一千零一十"), (10001, "一万零一"), (100010, "十万零一十"),
        (10000000, "一千万"), (100000001, "一亿零一"), (10001000, "一千万一千"),
        (123456789, "一亿二千三百四十五万六千七百八十九"),
    ],
)
def test_int_to_cn(n, expected):
    assert int_to_cn(n) == expected


@pytest.mark.parametrize(
    ("src", "expected"),
    [
        ("解方程2x+3=7", "解方程二x加三等于七"),
        ("UBE就要下降约2mV", "U B E就要下降约二毫伏"),
        ("A/D 转换", "A D 转换"),
        ("模/数转换", "模数转换"),
        ("约11–13分钟", "约十一到十三分钟"),
        ("温度在5-20度", "温度在五到二十度"),
        ("5-2=3", "五减二等于三"),
        ("芯片DAC0832", "芯片D A C零八三二"),
        ("按GB/T 50063", "按G B T 五零零六三"),
        ("拨打119", "拨打幺幺九"),
        ("D₀到Dₙ₋₁", "D 零到D n减一"),
        ("10⁻³", "十的负三次方"),
        ("√2/2", "二分之根号二"),
        ("f=1/(2πRC)", "f等于二派R C分之一"),
        ("R1//R2", "R一并R二"),
        ("tanφ1", "tangent斐一"),
        ("ui除以rbe", "u i除以r b e"),
        ("第 01 讲", "第一讲"),
        ("2个", "两个"),
        ("V1、V2组成", "V一、V二组成"),
        ("200人", "两百人"),
        ("220伏", "二百二十伏"),
        ("2008-08-08开学", "二零零八年八月八日开学"),
        ("13:10:36", "十三点十分三十六秒"),
        ("￥1.25", "一点二五元"),
        ("尾号1702", "尾号幺七零二"),
        ("流过Rb1的电流远大于IBQ", "流过R b一的电流远大于I B Q"),
        ("用Python画出图像", "用Python画出图像"),
        ("220V、10A", "二百二十伏、十安"),
        ("1kΩ电阻和4.7μF电容", "一千欧电阻和四点七微法电容"),
        ("x²-5x+6=0", "x的平方减五x加六等于零"),
        ("长5m，宽3.5cm", "长五米，宽三点五厘米"),
        ("x=3m", "x等于三m"),
        ("温度是-5℃", "温度是负五摄氏度"),
        ("概率是3/4", "概率是四分之三"),
        ("增长了12.5%", "增长了百分之十二点五"),
        ("2024年和2个苹果", "二零二四年和两个苹果"),
        ("x^2+y^-1", "x的平方加y的负一次方"),
        ("√2≈1.414", "根号二约等于一点四一四"),
        ("10:30上课", "十点三十分上课"),
        ("比例3:4", "比例三比四"),
        ("a≠b，a≥1", "a不等于b，a大于等于一"),
        ("2020-2021学年", "二零二零到二零二一学年"),
        ("第2个", "第二个"),
        ("2年级", "二年级"),
        ("二分之一写作1/2", "二分之一写作二分之一"),
        ("速度60km/h", "速度六十千米每小时"),
        ("面积是20cm²", "面积是二十平方厘米"),
        ("-x+1", "负x加一"),
        ("1,200,000人", "一百二十万人"),
        ("ａ＋ｂ＝３", "a加b等于三"),
        ("∵a>b，∴a-b>0", "因为a大于b，所以a减b大于零"),
        ("同学们，今天我们学习函数。", "同学们，今天我们学习函数。"),
    ],
)
def test_normalize(src, expected):
    assert normalize(src).text == expected


def test_latex_warns():
    r = normalize(r"\frac{1}{2}")
    assert r.warnings


def test_subject_symbol_tables():
    assert normalize("R1∥R2", subject="electrical").text == "R一并R二"
    assert normalize("R1∥R2", subject="math").text == "R一平行于R二"
    assert normalize("AB//CD", subject="math").text == "A B平行于C D"
    assert normalize("电阻5Ω", subject="electrical").text == "电阻五欧"
    assert normalize("Ω", subject="math").text == "奥米伽"
    assert normalize("τ").text == "陶"  # 名词委译名
    assert normalize("R1∥R2", subject="unknown").text == normalize("R1∥R2").text


def test_readings_protected_from_rules():
    readings = {"HOLD": "hold", "Modbus": "mod bus", "IC": "集成电路"}
    out = normalize("按HOLD键锁定，Modbus协议，IC与ICBO，用了2个", readings=readings).text
    assert out == "按hold键锁定，mod bus协议，集成电路与I C B O，用了两个"


def test_letter_reading_with_hyphens():
    # 字母缩写反复多读、漏读时，词典里加连字符读法：连字符不当减号读，也不影响包含它的更长缩写
    out = normalize("充到 DIAC 的转折电压，TRIAC 导通，x-1", subject="electrical", readings={"DIAC": "D-I-A-C"}).text
    assert out == "充到 D-I-A-C 的转折电压，T R I A C 导通，x减一"
