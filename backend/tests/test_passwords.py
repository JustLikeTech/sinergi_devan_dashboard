import pytest

from app.services.passwords import mask_email, mask_phone, normalize_phone, password_problems


def test_password_problems():
    assert password_problems("Abcdef1!") == []
    assert "password_too_short" in password_problems("Ab1!")
    assert "password_no_upper" in password_problems("abcdefg1!")
    assert "password_common" in password_problems("Password1!")
    assert "password_too_long" in password_problems("Aa1!" + "é" * 40)


def test_common_list_size():
    from app.services.passwords import COMMON

    assert len(COMMON) >= 500
    assert {"password1!", "sayang", "bismillah", "indonesia", "rahasia", "qwerty123"} <= COMMON


@pytest.mark.parametrize("raw", ["0812-3456-7890", "6281234567890", "+62 812 3456 7890"])
def test_normalize_phone(raw):
    assert normalize_phone(raw) == "+6281234567890"


def test_normalize_phone_invalid():
    with pytest.raises(ValueError, match="phone_invalid"):
        normalize_phone("12345")


def test_mask_phone():
    assert mask_phone("+6281234567890") == "0812 •••• 7890"


def test_mask_email():
    assert mask_email("budi@contoh.id") == "b•••@contoh.id"
