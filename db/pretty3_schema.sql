CREATE DATABASE IF NOT EXISTS pretty3_dev CHARACTER SET utf8mb4;
USE pretty3_dev;
CREATE TABLE IF NOT EXISTS conversions (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    original_filename VARCHAR(255) NOT NULL,
    width_mm DECIMAL(9,3) NOT NULL COMMENT '비율 유지 계산 후 적용한 가로 길이',
    height_mm DECIMAL(9,3) NOT NULL COMMENT '비율 유지 계산 후 적용한 세로 길이',
    thickness_mm DECIMAL(9,3) NOT NULL DEFAULT 3.000,
    keep_aspect_ratio BOOLEAN NOT NULL DEFAULT TRUE,
    keyring_enabled BOOLEAN NOT NULL DEFAULT FALSE,
    output_path VARCHAR(512) NOT NULL COMMENT '서버가 부여한 고유 상대경로',
    output_size_bytes BIGINT UNSIGNED NOT NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE KEY uq_conversions_output_path (output_path),
    CONSTRAINT chk_dimensions CHECK (width_mm > 0 AND height_mm > 0 AND thickness_mm > 0),
    CONSTRAINT chk_options CHECK (keep_aspect_ratio IN (0, 1) AND keyring_enabled IN (0, 1)),
    CONSTRAINT chk_file_size CHECK (output_size_bytes > 0),
    CONSTRAINT chk_names CHECK (CHAR_LENGTH(TRIM(original_filename)) > 0 AND CHAR_LENGTH(TRIM(output_path)) > 0)
) ENGINE=InnoDB DEFAULT CHARACTER SET=utf8mb4;
