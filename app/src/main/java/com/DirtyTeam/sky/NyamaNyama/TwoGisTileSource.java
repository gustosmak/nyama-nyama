package com.DirtyTeam.sky.NyamaNyama;

import org.osmdroid.tileprovider.tilesource.OnlineTileSourceBase;
import org.osmdroid.util.MapTileIndex;

public final class TwoGisTileSource extends OnlineTileSourceBase {

    static final String KEY = "935b0d6a-bd28-4cf0-ad7c-0d2b9cbe56c3";

    public TwoGisTileSource() {
        super(
                "2gis",
                2,
                18,
                256,
                "",
                new String[]{
                        "https://tile0.maps.2gis.com/tiles",
                        "https://tile1.maps.2gis.com/tiles",
                        "https://tile2.maps.2gis.com/tiles",
                        "https://tile3.maps.2gis.com/tiles",
                        "https://tile4.maps.2gis.com/tiles"
                }
        );
    }

    @Override
    public String getTileURLString(long pMapTileIndex) {
        return getBaseUrl()
                + "?x=" + MapTileIndex.getX(pMapTileIndex)
                + "&y=" + MapTileIndex.getY(pMapTileIndex)
                + "&z=" + MapTileIndex.getZoom(pMapTileIndex)
                + "&key=" + KEY;
    }
}
