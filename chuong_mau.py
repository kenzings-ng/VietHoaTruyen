"""Hiệu chỉnh vị trí và kiểu chữ riêng cho đúng bản PDF chương 1."""

from PIL import Image, ImageDraw
import numpy as np
import cv2


def foot(im):
    a = np.array(im)
    v = a[:, 0, :]
    n = im.height
    return next(
        (
            y + 1
            for y in range(n - 1, -1, -1)
            if max(abs(v[y].astype(float) - v[-5].astype(float))) > 8
        ),
        0,
    )


source = """2 15 1 236 118 black Thời Đại Kỳ Dị Toàn Cầu|AGE OF TERROR
2 32 120 218 151 black Chuyển thể từ tiểu thuyết mạng của tác giả Hắc Bạch Trà trên Feilu Novel.|Tiểu thuyết gốc: "Khoảnh khắc này! Toàn cầu bước vào thời đại kinh hoàng"
3 14 0 236 140 glow [Linh hồn quỷ], ban đầu chỉ xuất hiện trong các sự kiện siêu nhiên nhỏ lẻ, có những linh hồn thiện lành vô hại, cũng có những ác linh nguy hiểm.
5 12 0 238 80 glow Một trăm năm trước, ác linh đột nhiên tăng lên đáng kể, tàn sát loài người một cách bừa bãi.
6 47 267 200 300 glow Số lượng loài người giảm mạnh,
7 68 0 177 22 glow Vật lộn để sinh tồn.
8 98 117 176 145 glow Cho đến khi
8 40 248 210 285 glow 【Ngự Quỷ Sư】 xuất hiện.
10 65 267 190 301 glow Cái gọi là Ngự Quỷ Sư,
11 22 0 228 55 glow Là người sở hữu tiềm năng linh khí, điều khiển [Linh Hồn] để chống lại ác linh.
12 42 66 211 158 glow Mỗi linh hồn sẽ được liên kết với một vật phẩm đặc biệt, được gọi là [Tín Vật Linh Hồn].
13 19 84 232 208 glow Chỉ những đứa trẻ được chọn [Tín Vật Linh Hồn] thông qua nghi thức [Bách Nhật Trảo Nhữu], mới đủ tư cách vào trường chuyên biệt, trở thành ứng cử viên Ngự Quỷ Sư.
15 120 146 239 177 white Trường Ngự Quỷ Sư số 2 Liễu Thành
15 94 304 210 363 white Thật là hồi hộp quá, hôm nay là [Nghi Thức Khai Linh], sắp phải đánh thức [Linh Hồn Đồng Hành] rồi.
16 43 32 139 68 white Đúng vậy, lỡ như nghi thức thức tỉnh thất bại thì thảm rồi...
16 99 261 212 302 white Chỉ có thể cả đời làm một công cụ sinh sản trong nội thành thôi.
17 19 17 119 57 white Nghe nói thường dân trước 30 tuổi phải sinh 10 đứa con!
17 100 225 201 296 white Đó còn là chuyện tốt đấy... Nếu nghi thức mất kiểm soát, tỷ lệ sống sót của cậu chưa đến một phần mười đâu!
18 123 151 204 178 white Hình như có người đến.
19 93 36 199 80 white Cuối cùng cũng đợi được rồi, cơ hội để thay đổi vận mệnh.
19 33 247 141 301 white Lâm Phong, 18 tuổi|Học sinh trường Ngự Quỷ Sư
21 69 34 167 85 paper Chọn một tín vật có quỷ khí yếu ớt thế này, sau này muốn thức tỉnh cũng thành vấn đề.
22 134 151 225 196 paper Cứ vứt nó ở đây đi, đứa tiếp theo sắp sinh rồi.
23 31 15 162 64 paper Đây thật sự là [Tín vật Quỷ linh] sao? Chẳng cảm nhận được chút quỷ khí nào cả.
23 82 326 203 390 paper Giống như mày, là một phế vật, chi bằng gọi là phế vật quỷ linh đi, ha ha ha ha ha ha!
25 52 0 156 25 paper Tôi không phải phế vật!
27 78 207 190 260 paper Chỉ khi trở nên mạnh hơn, mới không bị người khác bắt nạt.
29 72 51 195 112 white Nghi thức Khai Linh hôm nay, mình nhất định phải thành công!
30 47 10 92 36 white Khụ!
31 78 11 183 69 white Xin chào các bạn, tôi là người phụ trách của Hiệp hội Ngự Quỷ Sư Liễu Thành.
31 30 103 137 154 white Cũng là người giám sát Nghi thức Khai Linh lần này.
32 150 130 249 171 dark Người phụ trách!? Hắn ta chính là hội trưởng của Hiệp hội Liễu Thành sao?
33 29 10 150 70 white Tôi sẽ không nói nhiều lời vô nghĩa nữa. Mời các vị lấy ra "Tín vật Quỷ Linh" trong tay mình.
33 4 150 86 176 dark Hắn là người hay là quỷ vậy?
35 98 26 219 69 white Hãy tập trung tinh thần vào tín vật.
36 80 42 214 92 white Một tín vật quỷ linh trông như thế này, có thể triệu hồi ra loại quỷ linh nào đây?
37 66 37 182 137 magic Sắc lệnh!
37 73 184 179 219 white Sau một thời gian dài “thai nghén”
39 62 54 194 109 white Hôm nay, chính là ngày các ngươi chính thức đánh thức bạn sinh quỷ linh của mình!
39 24 145 102 203 magic Sắc lệnh!
40 88 0 163 70 magic Bùm!
40 104 250 216 280 white Máu, máu, nhiều máu quá!
41 132 12 207 67 white Vật tín của tôi cũng có phản ứng rồi! Nóng quá!
41 95 93 119 120 magic Xì...
42 96 0 212 26 white Ơ, sao của tôi lại không có phản ứng?
42 26 64 176 137 white Trật tự! Dưới sự kích thích của quỷ khí của ta, vật tín của các ngươi có phản ứng, chứng tỏ quỷ linh cộng sinh của các ngươi vẫn còn.
43 25 10 109 53 white Phản ứng chút đi chứ!
43 76 192 187 234 white Tôi không muốn làm thường dân... Tôi không muốn làm công cụ sinh sản.
44 31 13 180 80 white Còn những người khác không có phản ứng, quỷ linh cộng sinh của các ngươi đã biến mất từ lâu, ta chỉ có thể tiếc nuối mời các ngươi rời đi.
45 87 14 205 76 white Thật vô lý! Ngươi... hoàn toàn không phải người! Dựa vào đâu mà bắt chúng ta nghe lời ngươi?
46 72 12 209 79 white Con người giấy này, chắc là linh hồn đồng hành được Ngự Quỷ Sư của hắn điều khiển để hành động thay thế nhỉ.
46 58 261 187 302 white Nhưng vấn đề nghiêm trọng nhất hiện tại là, linh hồn đồng hành của tôi......
47 76 219 178 254 paper Lại không hề có phản ứng!
48 1 0 247 18 white Chú thích: Trại trẻ mồ côi là cơ quan của chính phủ các thành phố để nhận nuôi trẻ mồ côi, trẻ bị bỏ rơi và trẻ mồ côi rất phổ biến trong nội thành.
48 64 27 165 85 white Hahahahaha, Lâm Phong, đồ rác rưởi từ trại trẻ mồ côi ra!
48 33 279 157 340 white Tôi đã nói từ lâu rồi, chỉ với cái nơ buồn cười của cậu, không thể nào thức tỉnh hồn linh được đâu!
49 94 216 218 271 white Hừ, Lâm Phong, ánh mắt gì thế kia~ Đồ công cụ mà còn muốn đánh Ngự Quỷ Sư tương lai sao? Hả??
50 132 12 243 62 white Còn mấy tên phế vật các ngươi nữa, còn không mau cút về quê đi!
50 121 254 215 312 white Đồ béo chết tiệt, mày có phải muốn ăn đòn không!
51 83 216 172 250 white Hôm nay tôi nhất định phải đánh cậu...
52 109 0 239 167 magic Đùng!
54 106 32 148 90 magic Đùng!
55 111 187 218 243 paper Đây chính là sức mạnh của 【Ngự Quỷ Sư】 ...
56 106 8 227 75 white Những người có tiềm chất Ngự Quỷ Sư và các ngươi đã không còn ở cùng một đẳng cấp nữa rồi. Còn không đi?
56 15 100 60 132 white Vâng...!
57 65 190 166 219 dark Tạm biệt nhé~ Lâm Phong phế vật.
58 16 26 138 78 paper Rất tốt. Những người còn lại, ta sẽ dạy các ngươi triệu hồi quỷ linh.
58 22 313 111 375 paper Cắn rách ngón tay, nhỏ máu lên tín vật. Dùng ý niệm cảm nhận......
59 65 21 135 54 paper Chẳng lẽ...
60 120 51 224 88 paper Mình thật sự chỉ là một...
61 94 11 160 45 white Thành công rồi!
62 53 9 161 60 white Tôi thành công rồi! Tôi cũng là Ngự Quỷ Sư rồi!
62 10 76 51 110 magic Cứu... cứu
62 58 263 145 297 white Tôi cũng thành công rồi!
63 97 0 171 84 magic Rầm
63 21 98 75 166 white A!
64 22 24 60 86 white Cứu... Cứu tôi
65 21 64 155 150 magic Xì xì
66 0 0 131 185 magic Xoẹt!
67 54 25 148 81 white Linh hồn cộng sinh của hắn là ác linh!!
67 138 127 201 174 magic Két!
68 14 80 103 150 magic Két!
68 115 109 234 174 white Chết tiệt! Hắn bị ác linh nhập rồi!
68 12 189 127 302 magic Xoẹt!
69 2 291 235 381 magic Phụt!
70 122 11 162 42 white Ưm~
70 84 42 115 133 magic Xoẹt!
71 136 12 211 56 white Chạy mau!!
71 50 54 138 108 magic Gầm
72 63 282 176 328 paper Vẫn chưa ra tay sao? Định dùng ác linh này để kiểm tra học sinh à?
73 22 143 186 302 magic Gầm!!
75 54 17 204 77 blue Phát hiện dao động của quỷ linh cộng sinh|Hệ thống kích hoạt
75 70 87 164 145 magic Đing~
75 76 262 152 298 paper Hả? Hệ thống?
76 157 105 221 154 magic Chì! Chì!
77 50 41 209 82 blue Đang khởi tạo Quỷ Linh cộng sinh...
77 52 222 102 278 magic Chì!
77 94 272 131 302 magic Chì!
78 94 37 237 182 magic Keng!!"""
from PIL import ImageFont
from collections import defaultdict
from functools import lru_cache

entries = defaultdict(list)
for line in source.strip().splitlines():
    n, x, y, r, b, s, t = line.split(None, 6)
    entries[int(n)].append((tuple(round(int(k) * 4.32) for k in (x, y, r, b)), s, t))


@lru_cache(None)
def font(size, bold):
    return ImageFont.truetype(
        "C:/Windows/Fonts/" + ("arialbd.ttf" if bold else "arial.ttf"), size
    )


def restore(im, box, mask):
    x, y, r, b = box
    if not mask.any():
        return
    pad = 85
    step = 12
    context = 12
    radius = 69
    win = (
        max(x - pad, 0),
        max(y - pad, 0),
        min(im.width, r + pad),
        min(im.height, b + pad),
    )
    a = np.asarray(im.crop(win)).copy()
    hh, ww = a.shape[:2]
    yy = y - win[1]
    xx = x - win[0]
    bad = np.zeros((hh, ww), np.uint8)
    bad[yy : yy + b - y, xx : xx + r - x] = mask
    # Padding supports strokes cut by an original page boundary.
    aa = cv2.copyMakeBorder(a, pad, pad, pad, pad, cv2.BORDER_REFLECT_101)
    mm = cv2.copyMakeBorder(bad, pad, pad, pad, pad, cv2.BORDER_REFLECT_101)
    safe = cv2.integral(mm)
    work = aa.copy()
    known = 1 - mm
    for j in range(yy + pad, yy + pad + b - y, step):
        for i in range(xx + pad, xx + pad + r - x, step):
            block = mm[j : j + step, i : i + step].astype(bool)
            if not block.any():
                continue
            top = max(0, j - radius)
            left = max(0, i - radius)
            bot = min(aa.shape[0], j + radius + step)
            right = min(aa.shape[1], i + radius + step)
            k = step + 2 * context
            src = aa[top:bot, left:right]
            tpl = work[
                j - context : j + step + context, i - context : i + step + context
            ]
            weights = known[
                j - context : j + step + context, i - context : i + step + context
            ]
            scores = cv2.matchTemplate(src, tpl, cv2.TM_SQDIFF, mask=weights)
            rows, cols = scores.shape
            sy = top + context
            sx = left + context

            def sums(dy, dx):
                return safe[sy + dy : sy + dy + rows, sx + dx : sx + dx + cols]

            dirty = sums(step, step) - sums(step, 0) - sums(0, step) + sums(0, 0)
            scores[dirty != 0] = np.inf
            if not np.isfinite(scores).any():
                continue
            q, p = np.unravel_index(np.argmin(scores), scores.shape)
            work[j : j + step, i : i + step][block] = aa[
                sy + q : sy + q + step, sx + p : sx + p + step
            ][block]
            known[j : j + step, i : i + step] = 1
    # Match donor tone without resampling the high-frequency ink texture.
    sample = work[pad : pad + hh, pad : pad + ww].astype(np.float32)
    low = cv2.GaussianBlur(sample, (0, 0), 4)
    mean = cv2.GaussianBlur(a, (0, 0), 3)
    half = cv2.resize(mean, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
    bm = cv2.resize(
        cv2.dilate(bad, np.ones((7, 7), np.uint8)),
        (half.shape[1], half.shape[0]),
        interpolation=cv2.INTER_AREA,
    )
    tone = cv2.resize(cv2.inpaint(half, bm, 4, cv2.INPAINT_TELEA), (ww, hh))
    patch = a.copy()
    patch[bad > 0] = np.clip(sample + tone - low, 0, 255)[bad > 0].astype("uint8")
    edit.paste(Image.fromarray(bad * 255), win[:2], Image.fromarray(bad * 255))
    im.paste(Image.fromarray(patch), win[:2])


def effect(im, box, t):
    x, y, r, b = box
    r = min(r, im.width)
    b = min(b, im.height)
    pad = 18
    win = (
        max(0, x - pad),
        max(0, y - pad),
        min(im.width, r + pad),
        min(im.height, b + pad),
    )
    raw = np.asarray(im.crop(win))
    oy = y - win[1]
    ox = x - win[0]
    h = b - y
    w = r - x
    rgb = raw[oy : oy + h, ox : ox + w].astype("int16")
    R, G, B = rgb.transpose(2, 0, 1)
    px = np.arange(w)[None, :] * 190 / w
    py = np.arange(h)[:, None] * 150 / h
    spread = rgb.max(2) - rgb.min(2)
    if current == 75:
        seed = (rgb.max(2) > 24) & ~((px < 37) & (py < 12)) & (py < 148)
        hue = "#fbfdff"
        outline = "#719cff"
    elif current in (37, 39):
        seed = (G - R > 22) & (B - R > 18) & (G > 78)
        hue = "#132327"
        outline = "#62ebec"
    elif current in (65, 66, 67, 68, 69, 70, 71, 73):
        seed = (
            (R - G > 20)
            & (R > 50)
            & ((R > B * 0.73) if current != 73 else (B > G + 10))
        )
        if current == 65:
            seed &= (G < 95) & ((R - G) > 35) & ((B - R) < 90)
        if current == 66:
            seed &= (py > 45) | (px > 89)
        if current == 71:
            seed &= py < 122
        if current == 73:
            seed &= (py > 77) | (px > 102)
        hue = "#271024"
        outline = "#ed71bc" if current != 69 else "#ed3448"
    elif current in (76, 77):
        seed = (B - R > 5) & (B - G > 22) & (G < 145) & (R > G + 4)
        hue = "#3f295f"
        outline = "#fff3ff"
    elif current == 78:
        seed = (R > 148) & (B > 190) & (G > 87) & (B - R > 0) & (py < 139)
        seed &= ((px > 112) | (py < 111) | (px > 57)) & ((py < 121) | (px < 91))
        hue = "#efd5ff"
        outline = "#3c2163"
    else:
        seed = rgb.max(2) < 65
        if current == 40:
            seed &= (py < 74) | (px < 142) | (px > 146) & (px < 175)
        if current == 41:
            seed &= (px > 38) & (py > 8)
        if current == 52:
            seed = (rgb.min(2) > 128) & (spread < 43)
        if current == 54:
            seed &= (px > 32) & (px < 183) & (py < 145)
        if current == 62:
            seed &= (px > 8) & (py > 12) & (py < 147)
        if current == 63:
            seed &= (py < 128) | (px > 63) & (px < 131)
        hue = "#241b2e" if current == 63 else "#151219"
        outline = "#fff9ee"
    sm = np.uint8(seed)
    k = 5 if current not in (52, 73) else 7
    ring = cv2.morphologyEx(
        sm, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))
    )
    contours, _ = cv2.findContours(ring, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    mask = np.zeros_like(sm)
    for contour in contours:
        if cv2.contourArea(contour) > max(6, w * h * 0.000075):
            cv2.drawContours(mask, [contour], -1, 1, -1)
    d = 9 if current in (40, 41, 54, 62, 76, 77) else 5
    mask = cv2.dilate(mask, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (d, d)))
    polygons = {
        37: [
            "4,142 5,45 24,28 44,3 56,0 61,49 118,101 125,125 72,116 49,143 30,149",
            "78,73 86,31 108,17 126,8 140,28 144,76 183,91 185,104 134,98 101,106",
        ],
        39: [
            "12,118 13,59 29,31 42,0 58,0 65,65 119,101 121,126 72,119 48,150 29,150",
            "86,61 90,19 119,4 135,6 145,67 180,88 178,105 133,99 108,100",
        ],
        40: [
            "5,119 6,50 43,42 60,7 105,0 122,2 118,32 132,65 129,91 71,149 23,148",
            "146,0 171,0 169,151 149,150",
        ],
        41: [
            "38,149 41,70 65,50 69,18 122,17 155,0 183,9 183,39 175,49 189,67 190,149"
        ],
        52: [
            "3,73 10,10 25,0 73,0 57,35 47,59 32,71",
            "36,94 56,37 74,0 143,0 143,51 127,48 104,74 100,120 84,120 84,51 66,49",
            "127,148 143,100 158,42 165,0 184,0 169,73 142,147",
        ],
        54: [
            "27,66 68,38 84,53 94,1 113,0 111,27 132,15 137,30 114,63 178,99 187,117 145,106 110,101 145,137 139,144 98,122 82,126 73,103 43,124"
        ],
        62: [
            "12,125 14,65 35,35 48,10 61,13 63,73 115,108 120,130 72,121 53,150 35,150",
            "88,80 92,31 120,19 140,17 150,73 179,88 185,103 142,99 116,113",
        ],
        63: [
            "12,52 58,37 83,45 73,81 43,115 18,117",
            "67,146 69,42 88,18 143,0 154,2 145,26 134,47 147,55 137,77 115,94 184,65 190,81 104,149",
        ],
        68: [
            "3,142 17,75 33,50 60,47 76,54 87,20 144,0 158,23 140,49 113,55 102,73 132,69 115,110 78,149 27,149",
            "116,150 135,89 156,31 168,4 186,4 181,40 143,148",
        ],
        73: [
            "0,150 11,113 26,95 37,95 55,149",
            "63,150 72,118 83,122 99,150",
            "102,132 118,43 127,34 137,34 130,88 120,148 99,148",
            "130,149 138,99 159,17 170,11 180,18 152,117 147,148",
        ],
        76: [
            "13,109 16,75 39,38 57,18 67,18 73,62 111,101 117,118 76,117 60,142 33,143",
            "85,73 84,33 106,21 129,16 139,58 175,91 178,102 138,100 109,102",
        ],
        77: [
            "9,103 14,69 44,37 52,13 69,13 72,62 124,101 138,119 89,115 59,146 34,144",
            "91,73 93,35 118,20 144,14 153,63 188,85 190,103 154,99 120,109",
        ],
        78: [
            "8,40 32,44 43,62 45,24 63,15 74,21 80,37 95,33 103,49 120,55 119,85 98,77 100,126 80,143 67,121 66,92 47,118 23,122 21,97 4,108",
            "113,110 116,53 123,3 145,3 140,39 129,97 129,131 109,132",
            "141,125 143,89 160,11 184,3 190,13 166,92 160,128",
        ],
    }

    def region(poly):
        pts = np.array([[float(z) for z in pair.split(",")] for pair in poly.split()])
        pts *= np.array([w / 190, h / 150])
        return pts.astype(np.int32)

    if current in polygons and not (current == 68 and t == "Két!"):
        restrict = np.zeros((h, w), np.uint8)
        for p in polygons[current]:
            cv2.fillPoly(restrict, [region(p)], 1)
        if current in (37, 39, 40, 41, 54, 62, 63, 76, 77, 78):
            dark = (
                (rgb.max(2) < 125)
                if current in (37, 39, 40, 41, 54, 62, 63)
                else ((B > R - 10) & (B - G > 9) & (G < 170))
            )
            sm = cv2.dilate(np.uint8(dark) & restrict, np.ones((7, 7), np.uint8))
            if current in (76, 77):
                sm |= np.uint8((rgb.min(2) > 175) & (spread < 66)) & restrict
            if current == 78:
                sm |= np.uint8((rgb.max(2) > 135)) & restrict
            mask |= sm
        else:
            mask |= restrict
    mask = cv2.dilate(
        mask,
        cv2.getStructuringElement(
            cv2.MORPH_ELLIPSE, (13, 13) if current not in (75, 70) else (3, 3)
        ),
    )
    full = np.zeros(raw.shape[:2], np.uint8)
    full[oy : oy + h, ox : ox + w] = mask
    if current == 75:
        clean = raw.copy()
        clean[full > 0] = 0
    else:
        scale = 0.40
        small = cv2.resize(raw, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        mm = cv2.resize(
            full.astype("float32"),
            (small.shape[1], small.shape[0]),
            interpolation=cv2.INTER_AREA,
        )
        padded = cv2.dilate(np.uint8(mm > 0.02), np.ones((3, 3), np.uint8))
        healed = cv2.resize(
            cv2.inpaint(small, padded, 4, cv2.INPAINT_TELEA),
            (raw.shape[1], raw.shape[0]),
            interpolation=cv2.INTER_CUBIC,
        )
        clean = raw.copy()
        clean[full > 0] = healed[full > 0]
    if current in (37, 39, 52, 62, 66, 67, 69, 71, 76, 78):
        restore(im, (x, y, r, b), mask)
        texture = np.asarray(im.crop(win)).astype(np.float32)
        grain = texture - cv2.GaussianBlur(texture, (0, 0), 3)
        clean[full > 0] = np.clip(clean.astype(np.float32) + grain * 0.80, 0, 255)[
            full > 0
        ]
    stencil = Image.fromarray(full * 255)
    edit.paste(255, win, stencil)
    im.paste(Image.fromarray(clean), win[:2])

    # Vietnamese lettering is rendered at high resolution, then shaped into the original effect.
    def usable(face, word):
        tofu = face.getmask(chr(0x10FFFD))
        return all(bytes(face.getmask(c)) != bytes(tofu) for c in word if c.isalpha())

    faces = (
        ["Inkfree.ttf", "segoeprb.ttf", "comicz.ttf"]
        if current == 75
        else ["MISTRAL.TTF", "FORTE.TTF", "segoeprb.ttf", "comicz.ttf"]
    )
    import unicodedata

    txt = t.rstrip("~")
    f = ImageFont.truetype(
        "C:/Windows/Fonts/" + ("Inkfree.ttf" if current == 75 else "MISTRAL.TTF"), 186
    )
    # Composite missing Vietnamese tone marks as brush strokes with the same ink and keyline.
    shaped = ""
    marks = []
    for ch in txt:
        if usable(f, ch):
            shaped += ch
            continue
        seq = unicodedata.normalize("NFD", ch)
        letter = seq[0]
        mods = list(seq[1:])
        if ch == "Đ":
            letter = "D"
            mods = ["bar"]
        if ch == "đ":
            letter = "d"
            mods = ["bar"]
        idx = len(shaped)
        shaped += letter
        marks.append((idx, mods))
    bb = f.getbbox(shaped, stroke_width=5)
    offx = 22 - bb[0]
    offy = 76 - bb[1]
    layer = Image.new(
        "RGBA",
        (bb[2] - bb[0] + 55 + (110 if current == 75 else 0), bb[3] - bb[1] + 140),
    )
    pen = ImageDraw.Draw(layer)
    sw = 3 if current == 75 else 5
    pen.text(
        (offx, offy), shaped, font=f, fill=hue, stroke_width=sw, stroke_fill=outline
    )
    for idx, mods in marks:
        letter = shaped[idx]
        a1, b1, a2, b2 = f.getbbox(letter)
        cx = offx + f.getlength(shaped[:idx]) + (a1 + a2) / 2
        yy = offy + b1 - 8
        for m in mods:
            path = {
                "\u0302": [(-17, -3), (0, -18), (16, -5)],
                "\u0306": [(-16, -13), (-8, -2), (6, 0), (17, -12)],
                "\u0301": [(-3, 0), (17, -19)],
                "\u0300": [(9, 0), (-9, -18)],
                "\u0303": [(-15, -2), (-5, -9), (6, -4), (16, -11)],
                "\u0309": [(-7, -12), (5, -16), (12, -11), (0, 1)],
                "bar": [(-26, 0), (20, -4)],
                "\u0323": [(-1, 0), (2, -1)],
            }.get(m, [])
            base = (
                offy + b2 + 15
                if m == "\u0323"
                else offy + (b1 + b2) * 0.5
                if m == "bar"
                else yy
            )
            pts = [(cx + dx, base + dy) for dx, dy in path]
            if pts:
                pen.line(pts, fill=outline, width=16, joint="curve")
                pen.line(pts, fill=hue, width=9, joint="curve")
            yy -= 23
    if current == 75:
        xx = layer.width - 118
        yy = offy + bb[1] + (bb[3] - bb[1]) * 0.59
        pen.polygon(
            [
                (xx, yy + 6),
                (xx + 20, yy - 8),
                (xx + 34, yy - 5),
                (xx + 105, yy - 34),
                (xx + 34, yy + 1),
                (xx + 19, yy + 1),
                (xx + 4, yy + 11),
            ],
            fill=outline,
        )
        pen.line(
            [
                (xx + 3, yy + 5),
                (xx + 18, yy - 4),
                (xx + 33, yy - 1),
                (xx + 90, yy - 27),
            ],
            fill=hue,
            width=3,
        )
    layer = layer.rotate(
        8 if current == 75 else 65 if current == 70 else 11,
        Image.Resampling.BICUBIC,
        expand=True,
    )
    layer = layer.crop(layer.getbbox())
    mh = min(h * 0.85, w * 0.67, 350)
    mw = min(w * 0.9, mh * layer.width / layer.height * 1.22)
    mh = min(mh, mw * layer.height / layer.width * 1.22)
    layer = layer.resize((max(1, int(mw)), max(1, int(mh))), Image.Resampling.LANCZOS)
    cx = 0.51
    cy = 0.50
    if current == 66:
        cy = 0.56
    pos = (int(x + w * cx - layer.width / 2), int(y + h * cy - layer.height / 2))
    alpha = layer.getchannel("A")
    im.paste(layer, pos, alpha)
    edit.paste(255, (*pos, pos[0] + layer.width, pos[1] + layer.height), alpha)


def write(im, box, s, t):
    if s == "magic":
        return effect(im, box, t)
    x, y, r, b = box
    r = min(r, im.width)
    b = min(b, im.height)
    w = r - x
    h = b - y
    patch = np.array(im.crop((x, y, r, b)))
    gray = cv2.cvtColor(patch, cv2.COLOR_RGB2GRAY)
    col = np.median(patch.reshape(-1, 3), axis=0)
    if s in ("white", "paper", "blue"):
        # Find the light balloon interior beyond the typesetting box, including enclosed strokes.
        pad = 30
        win = (
            max(0, x - pad),
            max(0, y - pad),
            min(im.width, r + pad),
            min(im.height, b + pad),
        )
        ext = np.asarray(im.crop(win))
        g = cv2.cvtColor(ext, cv2.COLOR_RGB2GRAY)
        lum = float(np.percentile(gray, 70))
        interior = np.uint8(g > max(73, lum - 47))
        contours, _ = cv2.findContours(
            interior, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE
        )
        domain = np.zeros_like(g)
        if contours:
            cv2.drawContours(domain, [max(contours, key=cv2.contourArea)], -1, 1, -1)
        domain = cv2.erode(domain, np.ones((7, 7), np.uint8))
        # The local light level follows the grain and shadows in the balloon.
        surface = cv2.morphologyEx(
            g, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (31, 31))
        )
        mask = np.uint8(
            (g.astype(float) < np.maximum(surface.astype(float) - 36, lum - 65))
            & (domain > 0)
        )
        seeds = np.uint8((g < lum * 0.52) & (domain > 0))
        mask &= cv2.dilate(seeds, np.ones((5, 5), np.uint8))
        mask = cv2.dilate(mask, np.ones((5, 5), np.uint8))
        sy = y - win[1]
        sx = x - win[0]
        mask = mask[sy : sy + h, sx : sx + w].copy()
        if s == "blue":
            mask = np.uint8(np.linalg.norm(patch.astype(float) - col, axis=2) > 38)
            mask = cv2.dilate(mask, np.ones((3, 3), np.uint8))
        patch = cv2.inpaint(patch, mask, 4, cv2.INPAINT_TELEA)
        stencil = Image.fromarray(mask.astype(np.uint8) * 255)
        edit.paste(255, (x, y, r, b), stencil)
        im.paste(Image.fromarray(patch), (x, y))
    elif s == "black" or t.startswith(("[Linh hồn quỷ]", "Một trăm năm trước")):
        # Original lettering on a uniform black field.
        mask = patch.max(2) > 5
        patch[mask] = 0
        stencil = Image.fromarray(mask.astype(np.uint8) * 255)
        edit.paste(255, (x, y, r, b), stencil)
        im.paste(Image.fromarray(patch), (x, y))
    elif t.startswith("Chỉ những đứa trẻ"):
        # Rebuild the black narrative field row by row, using the untouched grain beside each line.
        original = np.asarray(im)
        pix = np.arange(x, r)
        fade = np.clip(np.minimum(pix - x, r - 1 - pix) / 48, 0, 1)
        for j in range(h):
            row = original[y + j]
            ix = np.arange(w)
            west = row[48 + ix % 49].astype(float)
            east = row[im.width - 96 + ix % 48].astype(float)
            weight = (ix / (w - 1))[:, None]
            tone = west * (1 - weight) + east * weight
            alpha = (fade * min(1, j / 22))[:, None]
            patch[j] = np.rint(patch[j] * (1 - alpha) + tone * alpha)
            edit.paste(255, (x, y + j, r, y + j + 1))
        im.paste(Image.fromarray(patch), (x, y))
    elif s in ("glow", "dark"):
        c = patch.astype(np.int16)
        rr, gg, bb = c[:, :, 0], c[:, :, 1], c[:, :, 2]
        core = (
            ((gg > 172) & (bb > 164) & (gg - rr > 17))
            if s == "glow"
            else ((rr > 155) & (gg > 155) & (bb > 160) & (abs(rr - gg) < 45))
        )
        if t == "【Ngự Quỷ Sư】 xuất hiện.":
            gate = np.zeros_like(core)
            gate[38:133, 135:633] = True
            core &= gate & (abs(gg - bb) < 35)
        mask = cv2.dilate(
            core.astype("uint8"),
            cv2.getStructuringElement(
                cv2.MORPH_ELLIPSE, (13, 13) if s == "glow" else (7, 7)
            ),
        )
        if False and s == "glow" and t != "【Ngự Quỷ Sư】 xuất hiện.":
            nearby = cv2.dilate(
                mask, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (61, 61))
            )
            haze = ((gg - rr > 9) & (bb - rr > 6) & (gg > 19) & (nearby > 0)).astype(
                "uint8"
            )
            mask |= cv2.dilate(haze, np.ones((5, 5), np.uint8))
        restore(im, (x, y, r, b), mask)
    if s == "magic":
        # Offset Vietnamese effect lettering from the original illustrated strokes.
        h = min(h, 125)
        y = b - h
        w = min(w, 340)
        x = (x + r - w) // 2
        r = x + w
    dr = ImageDraw.Draw(im)
    bold = s in ("glow", "black", "magic", "dark", "blue")
    light = s in ("glow", "black", "magic", "dark")
    maxsize = (
        (81 if t.startswith("Thời Đại") else 50)
        if s == "black"
        else (71 if s == "magic" else 45 if bold else 42)
    )
    if s == "glow":
        groups = {
            "[Linh hồn quỷ]": [
                "[Linh hồn quỷ],",
                "ban đầu chỉ xuất hiện",
                "trong các sự kiện siêu nhiên nhỏ lẻ,",
                "có những linh hồn thiện lành vô hại,",
                "cũng có những ác linh nguy hiểm.",
            ],
            "Một trăm năm": [
                "Một trăm năm trước,",
                "ác linh đột nhiên tăng lên đáng kể,",
                "tàn sát loài người một cách bừa bãi.",
            ],
            "Là người sở": [
                "Là người sở hữu tiềm năng linh khí,",
                "điều khiển [Linh Hồn] để chống lại ác linh.",
            ],
            "Mỗi linh hồn": [
                "Mỗi linh hồn sẽ được",
                "liên kết với một vật phẩm đặc biệt,",
                "được gọi là [Tín Vật Linh Hồn].",
            ],
            "Chỉ những": [
                "Chỉ những đứa trẻ được chọn [Tín Vật Linh Hồn]",
                "thông qua nghi thức [Bách Nhật Trảo Nhữu],",
                "mới đủ tư cách vào trường chuyên biệt,",
                "trở thành ứng cử viên Ngự Quỷ Sư.",
            ],
        }
        lines = next(
            (lines for key, lines in groups.items() if t.startswith(key)),
            [t.replace("【", "[").replace("】", "]")],
        )
        raw = np.asarray(imgs[current - 1].crop(box)).astype(np.int16)
        red, green, blue = raw.transpose(2, 0, 1)
        bright = (green > 170) & (blue > 155) & (green - red > 23)
        counts = bright.sum(axis=1)
        active = np.flatnonzero(counts > max(6, counts.max() * 0.11))
        runs = [
            part
            for part in np.split(active, np.where(np.diff(active) > 9)[0] + 1)
            if len(part) > 3
        ]
        if len(runs) == len(lines):
            centers = [(int(q[0]) + int(q[-1])) / 2 for q in runs]
            maxfont = min(66, int(min((len(q) for q in runs)) * 1.20) + 5)
            widest = max(font(50, True).getlength(line) for line in lines)
            size = max(14, min(maxfont, int((w - 10) * 50 / widest)))
            f = font(size, True)
            sw = max(2, size // 16)
            for line, cy, q in zip(lines, centers, runs):
                cols = np.where(bright[q].any(axis=0))[0]
                cx = (cols[0] + cols[-1]) / 2 if len(cols) else w / 2
                half = f.getlength(line) / 2 + sw
                cx = np.clip(cx, half, w - half)
                bb = f.getbbox(line, anchor="ms")
                baseline = np.clip(cy - (bb[1] + bb[3]) / 2, sw - bb[1], h - sw - bb[3])
                pos = (x + cx, y + baseline)
                dr.text(
                    pos,
                    line,
                    font=f,
                    anchor="ms",
                    fill="#dcffff",
                    stroke_width=sw,
                    stroke_fill="#133743",
                )
                ImageDraw.Draw(edit).text(
                    pos,
                    line,
                    font=f,
                    anchor="ms",
                    fill=255,
                    stroke_width=sw,
                    stroke_fill=255,
                )
            return
    for sz in range(maxsize, 9, -1):
        f = font(sz, bold)
        ls = []
        for par in t.replace("【", "[").replace("】", "]").split("|"):
            cur = ""
            for word in par.split():
                test = (cur + " " + word).strip()
                if cur and f.getlength(test) > w - 10:
                    ls.append(cur)
                    cur = word
                else:
                    cur = test
            ls.append(cur)
        step = round(sz * 1.22)
        bounds = [f.getbbox(line, anchor="ls") for line in ls]
        top = min(i * step + bb[1] for i, bb in enumerate(bounds))
        bottom = max(i * step + bb[3] for i, bb in enumerate(bounds))
        if bottom - top <= h - 7 and max(f.getlength(l) for l in ls) <= w - 6:
            break
    baseline = (y + b - top - bottom) / 2
    for i, line in enumerate(ls):
        ImageDraw.Draw(edit).text(
            ((x + r) / 2, baseline + i * step),
            line,
            font=f,
            anchor="ms",
            fill=255,
            stroke_width=max(1, sz // 16) if light else 0,
            stroke_fill=255,
        )
        dr.text(
            ((x + r) / 2, baseline + i * step),
            line,
            font=f,
            anchor="ms",
            fill=("#dcffff" if s == "glow" else "white") if light else "#151820",
            stroke_width=max(1, sz // 16) if light else 0,
            stroke_fill="#133743" if s == "glow" else "#282032",
        )


def render(num):
    im = imgs[num - 1]
    im = im.crop((0, 0, im.width, foot(im))).convert("RGB")
    global edit, current
    current = num
    edit = Image.new("L", im.size, 0)
    for box, s, t in entries[num]:
        write(im, box, s, t)
    return im


def render_page(image, number):
    global imgs
    imgs = {number - 1: image}
    try:
        return render(number)
    finally:
        imgs.clear()
