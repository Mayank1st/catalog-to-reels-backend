"""P1: both importers, and what a CSV must not be able to do."""
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from PIL import Image, ImageDraw
from backend import catalog
from conftest import ROOT, real, until

HEAD = ",".join(catalog.COLUMNS) + "\n"
GOOD = "1,Mug,A mug,12,cad,home,https://example.com/a.jpg,2026-01-02\n"


def imported(client):
    return until(lambda: (c := client.get("/api/catalog").json())["import"]["state"] != "running" and c)


def test_mock_shop_gives_29_products(a):
    products = a.get("/api/catalog").json()["products"]
    assert len(products) == 29 and sum(not p["available_for_sale"] for p in products) == 3
    assert a.get(products[0]["photo_url"]).headers["content-type"] == "image/jpeg"


def test_sample_csv(b):
    data = (ROOT / "sample_data" / "brand_b.csv").read_bytes()
    assert b.post("/api/catalog/import/csv", files={"file": ("brand_b.csv", data)}).status_code == 202
    done = imported(b)
    assert done["import"]["state"] == "done" and len(done["products"]) == 9


def test_bad_rows_reject_the_file_and_keep_the_old_catalog(a):
    bad = HEAD + GOOD + "2,Cup,,,CAD,,https://example.com/b.jpg,2026-01-02\n3,Jar,,5,CAD,,http://example.com/c.jpg,2026-01-02\n"
    assert a.post("/api/catalog/import/csv", files={"file": ("x.csv", bad.encode())}).status_code == 202
    after = imported(a)
    assert after["import"]["errors"] == [{"row": 3, "message": "price is missing"}, {"row": 4, "message": "image_url must start with https://"}]
    assert len(after["products"]) == 29


@pytest.mark.parametrize("data", [b"", b"a,b\n1,2\n", HEAD.encode(), b"\xff\xfe\x00"])
def test_unusable_files_are_refused(b, data):
    assert b.post("/api/catalog/import/csv", files={"file": ("x.csv", data)}).status_code == 422


@pytest.mark.parametrize("url", ["https://localhost/x.jpg", "https://127.0.0.1/x.jpg", "https://169.254.169.254/x", "http://example.com/x.jpg"])
def test_photo_download_stays_off_this_machine(url):
    with pytest.raises(ValueError):
        real["catalog"]["fetch_photo"](url)


def test_too_few_products_cannot_start(b):
    b.post("/api/catalog/import/csv", files={"file": ("x.csv", (HEAD + GOOD).encode())})
    imported(b)
    token = b.get("/api/run-token").json()["run_token"]
    assert b.post("/api/batches", json={"run_token": token}).status_code == 422


def test_cut_out_keeps_small_details_and_refuses_lost_parts():
    photo = Image.new("RGB", (400, 400), (243, 243, 243))
    draw = ImageDraw.Draw(photo)
    draw.rectangle((100, 100, 300, 300), fill=(20, 90, 60))
    draw.rectangle((190, 110, 200, 116), fill=(240, 240, 240))  # a pale label
    mask = Image.new("L", photo.size)
    ImageDraw.Draw(mask).rectangle((100, 100, 300, 300), fill=255)
    ImageDraw.Draw(mask).rectangle((190, 110, 200, 116), fill=0)
    whole = catalog.checked_cut_out(photo.copy(), mask)
    assert whole.size == (201, 201) and whole.getpixel((95, 13)) == (240, 240, 240, 255)
    ImageDraw.Draw(mask).rectangle((100, 260, 300, 300), fill=0)  # a fifth of the product is gone
    assert catalog.checked_cut_out(photo.copy(), mask) is None


def test_white_on_near_white_is_a_guess_so_it_gets_the_card():
    """High Top Sneakers: the mask cut off a white toe, and nothing strongly coloured was missing."""
    photo = Image.new("RGB", (400, 400), (243, 243, 243))
    draw = ImageDraw.Draw(photo)
    draw.rectangle((100, 100, 300, 300), fill=(250, 250, 250))
    draw.rectangle((100, 280, 300, 300), fill=(190, 130, 70))  # the sole
    mask = Image.new("L", photo.size)
    ImageDraw.Draw(mask).rectangle((100, 100, 260, 300), fill=255)
    ImageDraw.Draw(mask).rectangle((100, 280, 300, 300), fill=255)
    assert catalog.checked_cut_out(photo, mask) is None


def test_a_pale_lining_is_noticed_and_a_small_loss_is_put_back():
    """Light Puffer lost its white lining; Frontpack lost a patch between its cords."""
    photo = Image.new("RGB", (400, 400), (243, 243, 243))
    draw = ImageDraw.Draw(photo)
    draw.rectangle((100, 100, 300, 300), fill=(20, 90, 60))
    draw.rectangle((160, 100, 240, 160), fill=(222, 229, 232))  # the lining: pale, with a faint tint
    mask = Image.new("L", photo.size)
    ImageDraw.Draw(mask).rectangle((100, 100, 300, 300), fill=255)
    lined = mask.copy()
    ImageDraw.Draw(lined).rectangle((160, 100, 240, 160), fill=0)
    assert catalog.checked_cut_out(photo.copy(), lined) is None
    ImageDraw.Draw(mask).rectangle((280, 190, 300, 210), fill=0)  # open at the side, so it is not a hole
    assert catalog.checked_cut_out(photo.copy(), mask).getpixel((192, 100)) == (20, 90, 60, 255)


def test_two_products_with_one_photo_are_cut_out_at_the_same_time(tmp_path, monkeypatch):
    photo = tmp_path / "a.jpg"
    image = Image.new("RGB", (400, 400), "white")
    image.paste((0, 128, 0), (80, 80, 320, 320))
    image.save(photo)
    (tmp_path / "cutout").touch()  # the tool is already built

    def tool(command, **options):
        Image.new("RGBA", (400, 400), (0, 0, 0, 0)).save(command[2])
        with Image.open(command[2]) as im:
            im.paste((0, 128, 0, 255), (80, 80, 320, 320))
            time.sleep(0.05)
            im.save(command[2])

    monkeypatch.setattr(catalog.subprocess, "run", tool)
    with ThreadPoolExecutor(4) as pool:
        assert set(pool.map(real["catalog"]["cut_out"], [photo] * 4)) == {tmp_path / "a.cut.png"}
    assert sorted(p.name for p in tmp_path.glob("a.*")) == ["a.cut.png", "a.jpg"]


def test_a_photo_that_cannot_be_cut_out_becomes_a_card_with_untouched_pixels(tmp_path):
    photo = tmp_path / "a.png"
    image = Image.new("RGB", (400, 400), "white")
    image.paste("red", (100, 150, 300, 250))
    image.save(photo)
    with Image.open(real["catalog"]["card"](photo)) as card:
        assert card.size == (248, 148) and card.getpixel((0, 0))[3] == 0
        assert card.convert("RGB").getpixel((124, 74)) == (255, 0, 0)
