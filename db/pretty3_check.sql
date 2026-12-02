USE pretty3_dev;
START TRANSACTION;
INSERT INTO conversions (original_filename, width_mm, height_mm, keyring_enabled, output_path, output_size_bytes)
VALUES ('동아리로고.png', 50.000, 40.000, FALSE, CONCAT('outputs/test-', UUID(), '.stl'), 12084);
SET @test_id = LAST_INSERT_ID();
SELECT * FROM conversions WHERE id = @test_id;
ROLLBACK;
SELECT COUNT(*) AS remaining_test_rows FROM conversions WHERE id = @test_id;
