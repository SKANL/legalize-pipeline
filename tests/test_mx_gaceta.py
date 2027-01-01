from scripts.mx_gaceta import issue_url


def test_issue_archive_buckets():
    assert issue_url(2931).endswith("/2901-3000/gaceta_2931.pdf")
    assert issue_url(2934, "Bis").endswith("/2901-3000/gaceta_2934Bis.pdf")
    assert issue_url(2700).endswith("/2601-2700/gaceta_2700.pdf")
