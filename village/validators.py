import re
from datetime import date
from django.core.exceptions import ValidationError

WEIGHTS = [7, 9, 10, 5, 8, 4, 2, 1, 6, 3, 7, 9, 10, 5, 8, 4, 2]
CHECKS = '10X98765432'

def identity(value):
    if not re.fullmatch(r'[1-9]\d{16}[0-9X]', value):
        raise ValidationError('身份证须为18位，末位X请使用大写。')
    try:
        born = date(int(value[6:10]), int(value[10:12]), int(value[12:14]))
    except ValueError:
        raise ValidationError('身份证出生日期无效。')
    if born > date.today() or born.year < 1900:
        raise ValidationError('身份证出生日期超出允许范围。')
    if CHECKS[sum(int(n)*w for n,w in zip(value[:17], WEIGHTS)) % 11] != value[-1]:
        raise ValidationError('身份证校验码不正确。')

def phone(value):
    if value and not re.fullmatch(r'1[3-9]\d{9}', value):
        raise ValidationError('手机号须为有效的11位号码。')

def bank_account(value):
    if value and not re.fullmatch(r'\d{12,30}', value):
        raise ValidationError('银行账号须为12至30位数字。')

def make_identity(number, born=date(1980,1,1)):
    stem = f'522631{born:%Y%m%d}{number%999+1:03}'
    return stem + CHECKS[sum(int(n)*w for n,w in zip(stem, WEIGHTS)) % 11]
