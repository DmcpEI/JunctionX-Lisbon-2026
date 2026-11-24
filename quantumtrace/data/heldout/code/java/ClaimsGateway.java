import java.security.KeyPair;
import java.security.KeyPairGenerator;
import java.security.MessageDigest;
import java.security.PublicKey;
import java.security.Signature;
import java.security.spec.ECGenParameterSpec;
import javax.crypto.Cipher;
import javax.crypto.KeyAgreement;
import javax.crypto.spec.IvParameterSpec;
import javax.crypto.spec.SecretKeySpec;

/** Forwards insurance claims to partner insurers. MD5 was removed from this class in v3. */
public final class ClaimsGateway {

    private static final String WRAP = "RSA/ECB/OAEPWithSHA-256AndMGF1Padding";
    private static final String LEGACY = "DESede/CBC/PKCS5Padding";
    private static final int RSA_BITS = 3072;

    public static KeyPair wrappingKeys() throws Exception {
        KeyPairGenerator gen = KeyPairGenerator.getInstance("RSA");
        gen.initialize(RSA_BITS);
        return gen.generateKeyPair();
    }

    public static byte[] wrap(PublicKey partner, byte[] sessionKey) throws Exception {
        Cipher cipher = Cipher.getInstance(WRAP);
        cipher.init(Cipher.ENCRYPT_MODE, partner);
        return cipher.doFinal(sessionKey);
    }

    public static KeyPair claimSigningKeys() throws Exception {
        KeyPairGenerator gen = KeyPairGenerator.getInstance("EC");
        gen.initialize(new ECGenParameterSpec("secp256r1"));
        return gen.generateKeyPair();
    }

    public static byte[] signClaim(KeyPair keys, byte[] claim) throws Exception {
        Signature s = Signature.getInstance("SHA256withECDSA");
        s.initSign(keys.getPrivate());
        s.update(claim);
        return s.sign();
    }

    public static byte[] agree(KeyPair mine, PublicKey theirs) throws Exception {
        KeyAgreement ka = KeyAgreement.getInstance("ECDH");
        ka.init(mine.getPrivate());
        ka.doPhase(theirs, true);
        return ka.generateSecret();
    }

    public static byte[] openLegacyClaim(byte[] key24, byte[] iv, byte[] blob) throws Exception {
        Cipher cipher = Cipher.getInstance(LEGACY);
        cipher.init(Cipher.DECRYPT_MODE, new SecretKeySpec(key24, "DESede"), new IvParameterSpec(iv));
        return cipher.doFinal(blob);
    }

    public static byte[] claimDigest(byte[] claim) throws Exception {
        return MessageDigest.getInstance("SHA-512").digest(claim);
    }
}
