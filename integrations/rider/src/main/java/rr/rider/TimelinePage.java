package rr.rider;

import com.google.gson.JsonObject;
import java.util.ArrayList;
import java.util.List;

/** Parse a whole page before replacing visible data; never infer hasMore from page size. */
record TimelinePage(long currentId, boolean hasMore, List<JsonObject> hits) {
    static TimelinePage read(JsonObject body, long after) {
        long current = body.get("currentId").getAsLong();
        boolean more = body.get("hasMore").getAsBoolean();
        var hits = new ArrayList<JsonObject>();
        long last = after;
        for (var item : body.getAsJsonArray("hits")) {
            var hit = item.getAsJsonObject();
            long id = hit.get("id").getAsLong();
            if (id <= last) throw new IllegalArgumentException("Timeline hit IDs did not advance");
            hits.add(hit); last = id;
        }
        if (more && hits.isEmpty()) throw new IllegalArgumentException("No cursor for the next timeline page");
        return new TimelinePage(current, more, List.copyOf(hits));
    }
}
