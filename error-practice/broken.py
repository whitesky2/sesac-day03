# 오류 읽기 연습용 파일입니다. 일부러 오류를 넣었습니다.
scores = {"국어": 90, "수학": 85, "영어": 78}

total = 0
for subject in scores:
    total = total + scores[subject]

print("합계:", total)
print("평균:", total / len(scores))
