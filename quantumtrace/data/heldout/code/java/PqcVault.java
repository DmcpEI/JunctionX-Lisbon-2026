import java.security.KeyPair;
import java.security.KeyPairGenerator;
import java.security.Signature;
import java.security.spec.NamedParameterSpec;
import javax.crypto.KEM;
import javax.crypto.KeyGenerator;
import javax.crypto.Mac;
import javax.crypto.SecretKey;
import javax.net.ssl.SSLContext;

public final class PqcVault {

    public static KeyPair kemKeys() throws Exception {
        KeyPairGenerator gen = KeyPairGenerator.getInstance("ML-KEM");
        gen.initialize(NamedParameterSpec.ML_KEM_768);
        return gen.generateKeyPair();
    }

    public static KEM.Encapsulated encapsulate(KeyPair keys) throws Exception {
        return KEM.getInstance("ML-KEM").newEncapsulator(keys.getPublic()).encapsulate();
    }

    public static byte[] signManifest(byte[] manifest) throws Exception {
        KeyPairGenerator gen = KeyPairGenerator.getInstance("ML-DSA");
        gen.initialize(NamedParameterSpec.ML_DSA_65);
        Signature s = Signature.getInstance("ML-DSA");
        s.initSign(gen.generateKeyPair().getPrivate());
        s.update(manifest);
        return s.sign();
    }

    public static SecretKey cacheKey() throws Exception {
        KeyGenerator gen = KeyGenerator.getInstance("AES");
        gen.init(128);
        return gen.generateKey();
    }

    public static byte[] legacyTag(SecretKey key, byte[] data) throws Exception {
        Mac mac = Mac.getInstance("HmacSHA1");
        mac.init(key);
        return mac.doFinal(data);
    }

    public static SSLContext partnerTls() throws Exception {
        return SSLContext.getInstance("TLSv1.1");
    }
}
