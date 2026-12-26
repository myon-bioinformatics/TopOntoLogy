"""pytest 用の入口。検査の正は unittest で、pytest は依存にしない。

ONTO・OnTautoLogy・分類表は vendor/ に置いた固定の写し（vendor.lock.json）を使う。隣の checkout は探さない。
"""

# 裸の pytest が、生成物や一時の checkout をこのリポジトリの検査として集めない。
collect_ignore = ["TaxOntOy", "otl", "build"]
