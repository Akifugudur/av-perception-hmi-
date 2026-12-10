import numpy as np

from nuscenes_subset import crop_to_image, nearest_lidar

K = np.array([[1000.0, 0, 800], [0, 1000.0, 450], [0, 0, 1]])


def test_nearest_lidar_matches_replay_pairing():
    lidar = [0, 50, 100, 150, 200, 250]
    cams = [10, 80, 160, 240]
    assert nearest_lidar(cams, lidar) == [0, 2, 3, 5]  # 80 -> 100 (|20| < |30|)


def test_crop_keeps_only_points_in_the_image_in_order():
    # camera = LiDAR frame here; columns x, y, z, intensity, ring
    pts = np.array([
        [0.0, 0.0, 10.0, 1, 0],     # image centre
        [0.0, 0.0, -10.0, 2, 0],    # behind
        [100.0, 0.0, 10.0, 3, 0],   # far right, u = 100800
        [7.9, 4.4, 10.0, 4, 0],     # u = 1590, v = 890: inside
        [8.3, 0.0, 10.0, 5, 0],     # u = 1630: inside the 50 px margin
        [0.0, 0.0, 0.3, 6, 0],      # too close
    ], dtype=np.float32)
    out = crop_to_image(pts, np.eye(4), K, 1600, 900)
    assert out.dtype == np.float32 and out.shape[1] == 5
    assert out[:, 3].tolist() == [1, 4, 5]
