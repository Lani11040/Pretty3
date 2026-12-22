-- Only for the dedicated account created by the MySQL container on first boot.
GRANT SELECT, INSERT ON pretty3_dev.conversions TO 'pretty3_app'@'%';
